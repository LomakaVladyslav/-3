import os
import sqlite3
import re
from flask import Flask, g, render_template, request, redirect, url_for, flash
from itertools import product

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_FOLDER = os.path.join(APP_DIR, "databases")
META_DB = os.path.join(APP_DIR, "meta.db")

os.makedirs(DB_FOLDER, exist_ok=True)

app = Flask(__name__)
app.secret_key = "dev-secret-key"


def get_meta_conn():
    conn = sqlite3.connect(META_DB)
    conn.row_factory = sqlite3.Row
    return conn

def init_meta():
    conn = get_meta_conn()
    cur = conn.cursor()
    cur.execute("""
    CREATE TABLE IF NOT EXISTS databases (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT UNIQUE NOT NULL,
        filename TEXT NOT NULL
    )""")
    conn.commit()
    conn.close()

init_meta()

def db_path(name):
    return os.path.join(DB_FOLDER, f"{name}.db")

def get_conn_for_db(name):
    path = db_path(name)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


TYPE_MAP = {
    "integer": "INTEGER",
    "real": "REAL",
    "char": "TEXT",
    "string": "TEXT",
    "stringinvl": "TEXT",
    "html": "TEXT"
}

def parse_columns_spec(spec_str):
    cols = []
    if not spec_str.strip():
        return cols
    parts = spec_str.split(",")
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if ":" in p:
            name, typ = p.split(":", 1)
            name = name.strip()
            typ = typ.strip().lower()
            sqlt = TYPE_MAP.get(typ)
            if not sqlt:
                raise ValueError(f"Невідомий тип '{typ}'. Доступні: {', '.join(TYPE_MAP.keys())}")
            cols.append((name, sqlt, typ))
        else:
            name = p.strip()
            cols.append((name, TYPE_MAP["string"], "string"))
    return cols


def validate_stringinvl(value):
    if not value or value.strip() == "":
        return True, ""

    pattern = r'^[a-zA-Zа-яА-ЯіІїЇєЄ0-9]+(-[a-zA-Zа-яА-ЯіІїЇєЄ0-9]+)*$'

    if re.match(pattern, value.strip()):
        return True, ""
    else:
        return False, f"Невірний формат stringinvl: '{value}'. Очікується формат 'слово-слово-слово' без пробілів"


def validate_html(value):

    if not value or value.strip() == "":
        return True, ""

    value = value.strip()

    if not value.lower().endswith('.html'):
        return False, f"Невірний формат html: '{value}'. Шлях повинен вести до .html файлу"

    if re.match(r'^[a-zA-Z]:[\\\/]|^[\\\/]|^[a-zA-Zа-яА-ЯіІїЇєЄ0-9._\-\\\/\s:]+\.html$', value):
        return True, ""
    else:
        return False, f"Невірний формат шляху html: '{value}'"


def validate_integer(value):
    """Validate integer type"""
    if not value or value.strip() == "":
        return True, ""

    try:
        int(value.strip())
        return True, ""
    except ValueError:
        return False, f"Невірний формат integer: '{value}'. Очікується ціле число"


def validate_real(value):
    """Validate real/float type"""
    if not value or value.strip() == "":
        return True, ""

    try:
        float(value.strip())
        return True, ""
    except ValueError:
        return False, f"Невірний формат real: '{value}'. Очікується число з плаваючою точкою"


def validate_text(value):
    return True, ""


def validate_field_value(value, data_type):
    if data_type == "stringinvl":
        return validate_stringinvl(value)
    elif data_type == "html":
        return validate_html(value)
    elif data_type == "integer":
        return validate_integer(value)
    elif data_type == "real":
        return validate_real(value)
    elif data_type in ["char", "string"]:
        return validate_text(value)
    else:
        return True, ""


def migrate_existing_table_types(name, table):
    conn = get_conn_for_db(name)
    cur = conn.cursor()

    cur.execute(f'PRAGMA table_info("{table}")')
    cols_info = cur.fetchall()

    columns_with_types = []
    for col in cols_info:
        col_name = col["name"]
        sqlite_type = col["type"].upper()

        if sqlite_type == "INTEGER":
            original_type = "integer"
        elif sqlite_type == "REAL":
            original_type = "real"
        elif sqlite_type == "TEXT":
            original_type = "string"
        else:
            original_type = "string"

        columns_with_types.append((col_name, sqlite_type, original_type))

    if columns_with_types:
        store_column_types(name, table, columns_with_types)
        print(f"Migrated table '{table}' with inferred types: {columns_with_types}")

    conn.close()


def get_column_types(name, table):

    conn = get_conn_for_db(name)
    cur = conn.cursor()

    cur.execute("""
    SELECT name FROM sqlite_master 
    WHERE type='table' AND name='_column_types'
    """)

    if cur.fetchone():
        cur.execute("""
        SELECT column_name, original_type 
        FROM _column_types 
        WHERE table_name = ?
        """, (table,))

        types_dict = {}
        for row in cur.fetchall():
            types_dict[row["column_name"]] = row["original_type"]

        conn.close()
        return types_dict

    conn.close()
    return {}


def store_column_types(name, table, columns_with_types):

    conn = get_conn_for_db(name)
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS _column_types (
        table_name TEXT NOT NULL,
        column_name TEXT NOT NULL,
        original_type TEXT NOT NULL,
        PRIMARY KEY (table_name, column_name)
    )""")

    for col_name, sql_type, original_type in columns_with_types:
        cur.execute("""
        INSERT OR REPLACE INTO _column_types (table_name, column_name, original_type)
        VALUES (?, ?, ?)
        """, (table, col_name, original_type))

    conn.commit()
    conn.close()


@app.route("/")
def index():
    conn = get_meta_conn()
    cur = conn.cursor()
    cur.execute("SELECT name, filename FROM databases ORDER BY name")
    dbs = cur.fetchall()
    conn.close()
    return render_template("index.html", databases=dbs)


@app.route("/create_db", methods=["POST"])
def create_db():
    name = request.form.get("name", "").strip()
    if not name:
        flash("Назва БД не може бути порожньою", "danger")
        return redirect(url_for("index"))

    filename = db_path(name)
    conn_meta = get_meta_conn()
    cur = conn_meta.cursor()
    try:
        if not os.path.exists(filename):
            sqlite3.connect(filename).close()
        cur.execute("INSERT INTO databases (name, filename) VALUES (?, ?)", (name, filename))
        conn_meta.commit()
        flash(f"БД '{name}' створено", "success")
    except sqlite3.IntegrityError:
        flash("БД з такою назвою вже існує", "warning")
    finally:
        conn_meta.close()
    return redirect(url_for("index"))


@app.route("/drop_db/<name>", methods=["POST"])
def drop_db(name):
    conn_meta = get_meta_conn()
    cur = conn_meta.cursor()
    cur.execute("SELECT filename FROM databases WHERE name = ?", (name,))
    row = cur.fetchone()
    if not row:
        flash("БД не знайдено", "danger")
        conn_meta.close()
        return redirect(url_for("index"))
    filename = row["filename"]
    cur.execute("DELETE FROM databases WHERE name = ?", (name,))
    conn_meta.commit()
    conn_meta.close()

    try:
        if os.path.exists(filename):
            os.remove(filename)
        flash(f"БД '{name}' видалено", "success")
    except Exception as e:
        flash(f"Помилка видалення файлу: {e}", "danger")
    return redirect(url_for("index"))


@app.route("/db/<name>")
def open_db(name):
    try:
        conn = get_conn_for_db(name)
    except Exception as e:
        flash(f"Не вдалося відкрити БД: {e}", "danger")
        return redirect(url_for("index"))
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    tables = [r["name"] for r in cur.fetchall() if r["name"] != "_column_types"]
    conn.close()
    return render_template("db.html", dbname=name, tables=tables)


@app.route("/db/<name>/create_table", methods=["POST"])
def create_table(name):
    table_name = request.form.get("table_name", "").strip()
    columns_spec = request.form.get("columns", "").strip()
    if not table_name:
        flash("Назва таблиці не може бути порожньою", "danger")
        return redirect(url_for("open_db", name=name))
    try:
        cols = parse_columns_spec(columns_spec)
    except ValueError as e:
        flash(str(e), "danger")
        return redirect(url_for("open_db", name=name))

    if not cols:
        flash("Вкажіть хоча б одну колонку", "danger")
        return redirect(url_for("open_db", name=name))

    cols_sql = ", ".join([f'"{c[0]}" {c[1]}' for c in cols])
    sql = f'CREATE TABLE "{table_name}" ({cols_sql})'
    try:
        conn = get_conn_for_db(name)
        cur = conn.cursor()
        cur.execute(sql)
        conn.commit()
        conn.close()

        store_column_types(name, table_name, cols)

        flash(f"Таблиця '{table_name}' створена", "success")
    except sqlite3.OperationalError as e:
        flash(f"Помилка створення таблиці: {e}", "danger")
    return redirect(url_for("open_db", name=name))


@app.route("/db/<name>/drop_table/<table>", methods=["POST"])
def drop_table(name, table):
    try:
        conn = get_conn_for_db(name)
        cur = conn.cursor()
        cur.execute(f'DROP TABLE IF EXISTS "{table}"')

        cur.execute("DELETE FROM _column_types WHERE table_name = ?", (table,))

        conn.commit()
        conn.close()
        flash(f"Таблиця '{table}' видалена", "success")
    except Exception as e:
        flash(f"Помилка: {e}", "danger")
    return redirect(url_for("open_db", name=name))


@app.route("/db/<name>/table/<table>")
def view_table(name, table):
    conn = get_conn_for_db(name)
    cur = conn.cursor()
    cur.execute(f'PRAGMA table_info("{table}")')
    cols_info = cur.fetchall()
    columns = [c["name"] for c in cols_info]
    cur.execute(f'SELECT rowid, * FROM "{table}"')
    rows = cur.fetchall()
    conn.close()

    column_types = get_column_types(name, table)

    if not column_types and columns:
        print(f"No column types found for table '{table}', attempting migration...")
        migrate_existing_table_types(name, table)
        column_types = get_column_types(name, table)
        print(f"After migration, column types: {column_types}")

    return render_template("table.html", dbname=name, tablename=table,
                           columns=columns, rows=rows, column_types=column_types)


@app.route("/db/<name>/table/<table>/insert", methods=["POST"])
def insert_row(name, table):
    conn = get_conn_for_db(name)
    cur = conn.cursor()
    cur.execute(f'PRAGMA table_info("{table}")')
    cols_info = cur.fetchall()
    columns = [c["name"] for c in cols_info]

    column_types = get_column_types(name, table)

    print(f"Column types for table {table}: {column_types}")

    values = []
    validation_errors = []

    for col in columns:
        v = request.form.get(col, "")

        col_type = column_types.get(col, "")

        print(f"Validating column '{col}' with type '{col_type}' and value '{v}'")

        is_valid, error_msg = validate_field_value(v, col_type)

        if not is_valid:
            validation_errors.append(f"Колонка '{col}': {error_msg}")

        values.append(v if v != "" else None)

    if validation_errors:
        for error in validation_errors:
            flash(error, "danger")
        conn.close()
        return redirect(url_for("view_table", name=name, table=table))

    placeholders = ", ".join(["?"] * len(values))
    cols_sql = ", ".join([f'"{c}"' for c in columns])
    q = f'INSERT INTO "{table}" ({cols_sql}) VALUES ({placeholders})'

    try:
        cur.execute(q, values)
        conn.commit()
        flash("Рядок додано", "success")
    except Exception as e:
        flash(f"Помилка вставки: {e}", "danger")
    finally:
        conn.close()

    return redirect(url_for("view_table", name=name, table=table))


@app.route("/db/<name>/table/<table>/delete/<int:rowid>", methods=["POST"])
def delete_row(name, table, rowid):
    try:
        conn = get_conn_for_db(name)
        cur = conn.cursor()
        cur.execute(f'DELETE FROM "{table}" WHERE rowid = ?', (rowid,))
        conn.commit()
        conn.close()
        flash("Рядок видалено", "success")
    except Exception as e:
        flash(f"Помилка видалення: {e}", "danger")
    return redirect(url_for("view_table", name=name, table=table))


@app.route("/db/<name>/table/<table>/edit/<int:rowid>", methods=["GET", "POST"])
def edit_row(name, table, rowid):
    conn = get_conn_for_db(name)
    cur = conn.cursor()
    cur.execute(f'PRAGMA table_info("{table}")')
    cols_info = cur.fetchall()
    columns = [c["name"] for c in cols_info]

    column_types = get_column_types(name, table)

    print(f"Column types for table {table}: {column_types}")

    if request.method == "GET":
        cur.execute(f'SELECT rowid, * FROM "{table}" WHERE rowid = ?', (rowid,))
        row = cur.fetchone()
        conn.close()
        if not row:
            flash("Рядок не знайдено", "danger")
            return redirect(url_for("view_table", name=name, table=table))
        return render_template("edit_row.html", dbname=name, tablename=table,
                               columns=columns, row=row, column_types=column_types)

    validation_errors = []
    values = []

    for col in columns:
        v = request.form.get(col, "")

        col_type = column_types.get(col, "")

        print(f"Validating column '{col}' with type '{col_type}' and value '{v}'")

        is_valid, error_msg = validate_field_value(v, col_type)

        if not is_valid:
            validation_errors.append(f"Колонка '{col}': {error_msg}")

        values.append(v if v != "" else None)

    if validation_errors:
        for error in validation_errors:
            flash(error, "danger")
        cur.execute(f'SELECT rowid, * FROM "{table}" WHERE rowid = ?', (rowid,))
        row = cur.fetchone()
        conn.close()
        return render_template("edit_row.html", dbname=name, tablename=table,
                               columns=columns, row=row, column_types=column_types)

    set_clause = ", ".join([f'"{c}" = ?' for c in columns])
    q = f'UPDATE "{table}" SET {set_clause} WHERE rowid = ?'
    try:
        cur.execute(q, values + [rowid])
        conn.commit()
        flash("Рядок оновлено", "success")
    except Exception as e:
        flash(f"Помилка оновлення: {e}", "danger")
    finally:
        conn.close()
    return redirect(url_for("view_table", name=name, table=table))


@app.route("/db/<name>/cross_join")
def cross_join_selection(name):
    conn = get_conn_for_db(name)
    cur = conn.cursor()
    cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    tables = [r["name"] for r in cur.fetchall() if r["name"] != "_column_types"]
    conn.close()
    return render_template("cross_join_select.html", dbname=name, tables=tables)


@app.route("/db/<name>/cross_join/result", methods=["POST"])
def cross_join_result(name):
    selected_tables = request.form.getlist("tables")
    if len(selected_tables) < 2:
        flash("Виберіть хоча б дві таблиці для cross join", "danger")
        return redirect(url_for("cross_join_selection", name=name))

    try:
        conn = get_conn_for_db(name)
        cur = conn.cursor()

        tables_data = {}
        columns_info = {}

        for table in selected_tables:
            cur.execute(f'PRAGMA table_info("{table}")')
            cols_info = cur.fetchall()
            columns_info[table] = [c["name"] for c in cols_info]

            cur.execute(f'SELECT * FROM "{table}"')
            tables_data[table] = cur.fetchall()

        result = []
        for combination in product(*[tables_data[table] for table in selected_tables]):
            row = {}
            for i, table in enumerate(selected_tables):
                table_data = combination[i]
                for j, col in enumerate(columns_info[table]):
                    row[f"{table}.{col}"] = table_data[j]
            result.append(row)

        conn.close()

        all_columns = []
        for table in selected_tables:
            for col in columns_info[table]:
                all_columns.append(f"{table}.{col}")

        return render_template("cross_join_result.html",
                               dbname=name,
                               tables=selected_tables,
                               columns=all_columns,
                               rows=result)

    except Exception as e:
        flash(f"Помилка при виконанні cross join: {e}", "danger")
        return redirect(url_for("cross_join_selection", name=name))


if __name__ == "__main__":
    app.run(debug=True)