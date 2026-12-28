from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from werkzeug.utils import secure_filename
import sqlite3
import os
import json
import mimetypes
import uuid

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRONTEND_DIR = os.environ.get('KANBAN_FRONTEND',
    '/app/frontend' if os.path.isdir('/app/frontend')
    else os.path.join(BASE_DIR, 'frontend'))

app = Flask(__name__, static_folder=FRONTEND_DIR, static_url_path='')
_max_body_mb = os.environ.get('KANBAN_MAX_BODY_MB', '50').strip()
try:
    _max_body_mb_value = int(_max_body_mb)
except ValueError:
    _max_body_mb_value = 50
if _max_body_mb_value > 0:
    app.config['MAX_CONTENT_LENGTH'] = _max_body_mb_value * 1024 * 1024

# CORS: open by default for easy self-hosting; set KANBAN_CORS_ORIGINS to restrict.
# Examples: "*" (default), "https://example.com,http://localhost:8080", or "none" to disable.
_cors_origins = os.environ.get('KANBAN_CORS_ORIGINS', '*').strip()
if _cors_origins.lower() in ('none', 'same-origin', 'off', 'disabled'):
    pass  # no CORS headers (same-origin only)
elif _cors_origins == '*':
    CORS(app)
else:
    CORS(app, origins=[o.strip() for o in _cors_origins.split(',') if o.strip()])

DB_PATH = os.environ.get('KANBAN_DB',
    '/data/k.sqlite' if os.path.isdir('/data')
    else os.path.join(BASE_DIR, 'data', 'k.sqlite'))

UPLOAD_DIR = os.environ.get('KANBAN_UPLOAD_DIR',
    '/data/uploads' if os.path.isdir('/data')
    else os.path.join(BASE_DIR, 'data', 'uploads'))
_default_upload_types = 'image/*,application/pdf,text/plain,text/markdown,text/csv,application/json,application/zip,application/x-zip-compressed'
ALLOWED_UPLOAD_TYPES = [t.strip().lower() for t in os.environ.get('KANBAN_ALLOWED_UPLOAD_TYPES', _default_upload_types).split(',') if t.strip()]

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn

def get_json():
    data = request.get_json(silent=True)
    if data is None:
        return None, ('Invalid JSON', 400)
    return data, None


def is_upload_allowed(filename, mimetype):
    mimetype = (mimetype or '').lower()
    ext = os.path.splitext(filename or '')[1].lower()
    guessed, _ = mimetypes.guess_type(filename or '')
    guessed = (guessed or '').lower()
    for rule in ALLOWED_UPLOAD_TYPES:
        if rule in ('*/*', '*'):
            return True
        if rule.startswith('.'):
            if ext == rule:
                return True
        elif rule.endswith('/*'):
            prefix = rule[:-1]
            if mimetype.startswith(prefix) or guessed.startswith(prefix):
                return True
        else:
            if mimetype == rule or guessed == rule:
                return True
    return False

@app.errorhandler(sqlite3.IntegrityError)
def handle_integrity_error(e):
    return jsonify({'error': 'database integrity error'}), 400

@app.errorhandler(413)
def handle_too_large(e):
    return jsonify({'error': 'request body too large'}), 413

@app.errorhandler(ValueError)
def handle_value_error(e):
    return jsonify({'error': 'invalid input'}), 400

@app.errorhandler(TypeError)
def handle_type_error(e):
    return jsonify({'error': 'invalid input'}), 400

def init_db():
    db_dir = os.path.dirname(DB_PATH)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    conn = get_db()
    try:
        conn.execute('''CREATE TABLE IF NOT EXISTS columns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            order_index INTEGER NOT NULL,
            background_color TEXT DEFAULT '#dfe1e6',
            accent_color TEXT DEFAULT '#90a4ae',
            width INTEGER DEFAULT 280,
            height TEXT DEFAULT '',
            radius INTEGER DEFAULT 12,
            wip_limit INTEGER DEFAULT 0
        )''')
        conn.execute('''CREATE TABLE IF NOT EXISTS cards (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            column_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            description TEXT DEFAULT '',
            color TEXT DEFAULT '#ffffff',
            order_index INTEGER NOT NULL,
            trashed INTEGER DEFAULT 0,
            done INTEGER DEFAULT 0,
            deadline TEXT,
            tags TEXT DEFAULT '[]',
            archived INTEGER DEFAULT 0,
            attachments TEXT DEFAULT '[]',
            FOREIGN KEY (column_id) REFERENCES columns(id) ON DELETE CASCADE
        )''')
        conn.execute('''CREATE TABLE IF NOT EXISTS todos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            card_id INTEGER NOT NULL,
            text TEXT NOT NULL,
            checked INTEGER DEFAULT 0,
            order_index INTEGER NOT NULL,
            FOREIGN KEY (card_id) REFERENCES cards(id) ON DELETE CASCADE
        )''')
        conn.execute('CREATE INDEX IF NOT EXISTS idx_cards_column_order ON cards(column_id, trashed, order_index)')
        conn.execute('CREATE INDEX IF NOT EXISTS idx_todos_card_order ON todos(card_id, order_index)')
        # migrations for existing databases
        for migration in [
            ("ALTER TABLE columns ADD COLUMN radius INTEGER DEFAULT 12",),
            ("ALTER TABLE columns ADD COLUMN wip_limit INTEGER DEFAULT 0",),
            ("ALTER TABLE cards ADD COLUMN trashed INTEGER DEFAULT 0",),
            ("ALTER TABLE cards ADD COLUMN done INTEGER DEFAULT 0",),
            ("ALTER TABLE cards ADD COLUMN deadline TEXT",),
            ("ALTER TABLE cards ADD COLUMN tags TEXT DEFAULT '[]'",),
            ("ALTER TABLE cards ADD COLUMN archived INTEGER DEFAULT 0",),
            ("ALTER TABLE cards ADD COLUMN attachments TEXT DEFAULT '[]'",),
        ]:
            try:
                conn.execute(migration[0])
                conn.commit()
            except sqlite3.OperationalError:
                pass
        if conn.execute('SELECT COUNT(*) FROM columns').fetchone()[0] == 0:
            defaults = [('A Fazer', 0, '#ffecb3', '#ffa726', 280, '', 12), ('Em Andamento', 1, '#bbdefb', '#42a5f5', 280, '', 12), ('Concluído', 2, '#c8e6c9', '#66bb6a', 280, '', 12)]
            for title, order, bg, accent, w, h, r in defaults:
                conn.execute('INSERT INTO columns (title, order_index, background_color, accent_color, width, height, radius) VALUES (?, ?, ?, ?, ?, ?, ?)', (title, order, bg, accent, w, h, r))
        conn.commit()
    finally:
        conn.close()

@app.route('/')
def index():
    return send_from_directory(FRONTEND_DIR, 'index.html')

@app.route('/api/columns', methods=['GET'])
def get_columns():
    conn = get_db()
    try:
        rows = conn.execute('SELECT * FROM columns ORDER BY order_index').fetchall()
        return jsonify([dict(r) for r in rows])
    finally:
        conn.close()

@app.route('/api/columns', methods=['POST'])
def create_column():
    data, err = get_json()
    if err:
        return jsonify({'error': err[0]}), err[1]
    if not data or 'title' not in data:
        return jsonify({'error': 'title is required'}), 400
    title = data['title'].strip()
    if not title:
        return jsonify({'error': 'title cannot be empty'}), 400
    conn = get_db()
    try:
        cur = conn.execute(
            """INSERT INTO columns (title, order_index, background_color, accent_color, width, height, radius)
               VALUES (?, (SELECT COALESCE(MAX(order_index), 0) + 1 FROM columns), ?, ?, ?, ?, ?)""",
            (title, data.get('background_color', '#dfe1e6'), data.get('accent_color', '#90a4ae'), data.get('width', 280), data.get('height', ''), data.get('radius', 12))
        )
        conn.commit()
        col_id = cur.lastrowid
        row = conn.execute('SELECT * FROM columns WHERE id = ?', (col_id,)).fetchone()
        return jsonify(dict(row)), 201
    finally:
        conn.close()

@app.route('/api/columns/<int:col_id>', methods=['PUT'])
def update_column(col_id):
    data, err = get_json()
    if err:
        return jsonify({'error': err[0]}), err[1]
    if not data:
        return jsonify({'error': 'request body is required'}), 400
    conn = get_db()
    try:
        allowed_fields = {'title', 'order_index', 'background_color', 'accent_color', 'width', 'height', 'radius', 'wip_limit'}
        fields = {}
        for k, v in data.items():
            if k not in allowed_fields:
                continue
            if k in ('order_index', 'width', 'radius', 'wip_limit'):
                try:
                    fields[k] = int(v)
                except (TypeError, ValueError):
                    return jsonify({'error': f'{k} must be an integer'}), 400
            elif k == 'title':
                title = str(v).strip()
                if not title:
                    return jsonify({'error': 'title cannot be empty'}), 400
                fields[k] = title
            else:
                fields[k] = v
        if not fields:
            return jsonify({'error': 'no valid fields to update'}), 400
        set_clause = ', '.join(f'{k} = ?' for k in fields)
        vals = list(fields.values()) + [col_id]
        conn.execute(f'UPDATE columns SET {set_clause} WHERE id = ?', vals)
        conn.commit()
        row = conn.execute('SELECT * FROM columns WHERE id = ?', (col_id,)).fetchone()
        if not row:
            return jsonify({'error': 'column not found'}), 404
        return jsonify(dict(row))
    finally:
        conn.close()

@app.route('/api/columns/<int:col_id>', methods=['DELETE'])
def delete_column(col_id):
    conn = get_db()
    try:
        conn.execute('UPDATE cards SET trashed = 1, archived = 0 WHERE column_id = ?', (col_id,))
        conn.execute('DELETE FROM columns WHERE id = ?', (col_id,))
        conn.commit()
        return '', 204
    finally:
        conn.close()

@app.route('/api/columns/<int:col_id>/cards', methods=['GET'])
def get_cards(col_id):
    conn = get_db()
    try:
        rows = conn.execute('SELECT * FROM cards WHERE column_id = ? AND trashed = 0 AND archived = 0 ORDER BY order_index', (col_id,)).fetchall()
        return jsonify([dict(r) for r in rows])
    finally:
        conn.close()

@app.route('/api/cards', methods=['GET'])
def get_all_cards():
    conn = get_db()
    try:
        rows = conn.execute('SELECT * FROM cards WHERE trashed = 0 AND archived = 0 ORDER BY column_id, order_index').fetchall()
        return jsonify([dict(r) for r in rows])
    finally:
        conn.close()

@app.route('/api/cards', methods=['POST'])
def create_card():
    data, err = get_json()
    if err:
        return jsonify({'error': err[0]}), err[1]
    if not data or 'column_id' not in data or 'title' not in data:
        return jsonify({'error': 'column_id and title are required'}), 400
    title = str(data['title']).strip()
    conn = get_db()
    try:
        col = conn.execute('SELECT id FROM columns WHERE id = ?', (data['column_id'],)).fetchone()
        if not col:
            return jsonify({'error': 'column not found'}), 404
        tags = data.get('tags', [])
        if isinstance(tags, str):
            try:
                tags = json.loads(tags)
            except Exception:
                tags = []
        if not isinstance(tags, list):
            tags = []
        attachments = data.get('attachments', [])
        if isinstance(attachments, str):
            try:
                attachments = json.loads(attachments)
            except Exception:
                attachments = []
        if not isinstance(attachments, list):
            attachments = []
        cur = conn.execute(
            """INSERT INTO cards (column_id, title, description, color, deadline, tags, attachments, order_index)
               VALUES (?, ?, ?, ?, ?, ?, ?, (SELECT COALESCE(MAX(order_index), 0) + 1 FROM cards WHERE column_id = ?))""",
            (data['column_id'], title, data.get('description', ''), data.get('color', '#ffffff'), data.get('deadline'), json.dumps(tags), json.dumps(attachments), data['column_id'])
        )
        conn.commit()
        card_id = cur.lastrowid
        row = conn.execute('SELECT * FROM cards WHERE id = ?', (card_id,)).fetchone()
        return jsonify(dict(row)), 201
    finally:
        conn.close()

@app.route('/api/cards/<int:card_id>', methods=['PUT'])
def update_card(card_id):
    data, err = get_json()
    if err:
        return jsonify({'error': err[0]}), err[1]
    if not data:
        return jsonify({'error': 'request body is required'}), 400
    conn = get_db()
    try:
        allowed_fields = {'title', 'description', 'column_id', 'color', 'done', 'deadline', 'order_index', 'tags', 'attachments'}
        fields = {}
        for k, v in data.items():
            if k not in allowed_fields:
                continue
            if k == 'done':
                try:
                    fields[k] = int(v)
                except (TypeError, ValueError):
                    return jsonify({'error': 'done must be an integer'}), 400
            elif k in ('order_index', 'column_id'):
                try:
                    fields[k] = int(v)
                except (TypeError, ValueError):
                    return jsonify({'error': f'{k} must be an integer'}), 400
            elif k == 'title':
                fields[k] = str(v).strip()
            elif k == 'tags':
                tags = v
                if isinstance(tags, str):
                    try:
                        tags = json.loads(tags)
                    except Exception:
                        tags = []
                if not isinstance(tags, list):
                    tags = []
                fields[k] = json.dumps(tags)
            elif k == 'attachments':
                attachments = v
                if isinstance(attachments, str):
                    try:
                        attachments = json.loads(attachments)
                    except Exception:
                        attachments = []
                if not isinstance(attachments, list):
                    attachments = []
                fields[k] = json.dumps(attachments)
            else:
                fields[k] = v
        if not fields:
            return jsonify({'error': 'no valid fields to update'}), 400
        set_clause = ', '.join(f'{k} = ?' for k in fields)
        vals = list(fields.values()) + [card_id]
        conn.execute(f'UPDATE cards SET {set_clause} WHERE id = ?', vals)
        conn.commit()
        row = conn.execute('SELECT * FROM cards WHERE id = ?', (card_id,)).fetchone()
        if not row:
            return jsonify({'error': 'card not found'}), 404
        return jsonify(dict(row))
    finally:
        conn.close()

@app.route('/api/cards/<int:card_id>', methods=['DELETE'])
def delete_card(card_id):
    conn = get_db()
    try:
        conn.execute('UPDATE cards SET trashed = 1 WHERE id = ?', (card_id,))
        conn.commit()
        return '', 204
    finally:
        conn.close()

@app.route('/api/cards/<int:card_id>/todos', methods=['GET'])
def get_todos(card_id):
    conn = get_db()
    try:
        rows = conn.execute('SELECT * FROM todos WHERE card_id = ? ORDER BY order_index', (card_id,)).fetchall()
        return jsonify([dict(r) for r in rows])
    finally:
        conn.close()

@app.route('/api/todos', methods=['GET'])
def get_all_todos():
    conn = get_db()
    try:
        rows = conn.execute('SELECT * FROM todos ORDER BY card_id, order_index').fetchall()
        return jsonify([dict(r) for r in rows])
    finally:
        conn.close()

@app.route('/api/todos', methods=['POST'])
def create_todo():
    data, err = get_json()
    if err:
        return jsonify({'error': err[0]}), err[1]
    if not data or 'card_id' not in data or 'text' not in data:
        return jsonify({'error': 'card_id and text are required'}), 400
    text = str(data['text']).strip()
    if not text:
        return jsonify({'error': 'text cannot be empty'}), 400
    conn = get_db()
    try:
        card = conn.execute('SELECT id FROM cards WHERE id = ?', (data['card_id'],)).fetchone()
        if not card:
            return jsonify({'error': 'card not found'}), 404
        cur = conn.execute(
            """INSERT INTO todos (card_id, text, checked, order_index)
               VALUES (?, ?, 0, (SELECT COALESCE(MAX(order_index), 0) + 1 FROM todos WHERE card_id = ?))""",
            (data['card_id'], text, data['card_id'])
        )
        conn.commit()
        todo_id = cur.lastrowid
        row = conn.execute('SELECT * FROM todos WHERE id = ?', (todo_id,)).fetchone()
        return jsonify(dict(row)), 201
    finally:
        conn.close()

@app.route('/api/todos/<int:todo_id>', methods=['PUT'])
def update_todo(todo_id):
    data, err = get_json()
    if err:
        return jsonify({'error': err[0]}), err[1]
    if not data:
        return jsonify({'error': 'request body is required'}), 400
    conn = get_db()
    try:
        allowed_fields = {'text', 'checked', 'order_index'}
        fields = {}
        for k, v in data.items():
            if k not in allowed_fields:
                continue
            if k == 'checked':
                try:
                    fields[k] = int(v)
                except (TypeError, ValueError):
                    return jsonify({'error': 'checked must be an integer'}), 400
            elif k == 'order_index':
                try:
                    fields[k] = int(v)
                except (TypeError, ValueError):
                    return jsonify({'error': 'order_index must be an integer'}), 400
            elif k == 'text':
                text = str(v).strip()
                if not text:
                    return jsonify({'error': 'text cannot be empty'}), 400
                fields[k] = text
            else:
                fields[k] = v
        if not fields:
            return jsonify({'error': 'no valid fields to update'}), 400
        set_clause = ', '.join(f'{k} = ?' for k in fields)
        vals = list(fields.values()) + [todo_id]
        conn.execute(f'UPDATE todos SET {set_clause} WHERE id = ?', vals)
        conn.commit()
        row = conn.execute('SELECT * FROM todos WHERE id = ?', (todo_id,)).fetchone()
        if not row:
            return jsonify({'error': 'todo not found'}), 404
        return jsonify(dict(row))
    finally:
        conn.close()

@app.route('/api/todos/<int:todo_id>', methods=['DELETE'])
def delete_todo(todo_id):
    conn = get_db()
    try:
        conn.execute('DELETE FROM todos WHERE id = ?', (todo_id,))
        conn.commit()
        return '', 204
    finally:
        conn.close()

@app.route('/api/cards/archived', methods=['GET'])
def get_archived():
    conn = get_db()
    try:
        rows = conn.execute('SELECT * FROM cards WHERE archived = 1 AND trashed = 0 ORDER BY id DESC').fetchall()
        return jsonify([dict(r) for r in rows])
    finally:
        conn.close()

@app.route('/api/cards/<int:card_id>/archive', methods=['PUT'])
def archive_card(card_id):
    conn = get_db()
    try:
        conn.execute('UPDATE cards SET archived = 1, trashed = 0 WHERE id = ?', (card_id,))
        conn.commit()
        return '', 204
    finally:
        conn.close()

@app.route('/api/cards/<int:card_id>/unarchive', methods=['PUT'])
def unarchive_card(card_id):
    conn = get_db()
    try:
        conn.execute('UPDATE cards SET archived = 0 WHERE id = ?', (card_id,))
        conn.commit()
        return '', 204
    finally:
        conn.close()

@app.route('/api/cards/trash', methods=['GET'])
def get_trash():
    conn = get_db()
    try:
        rows = conn.execute('SELECT * FROM cards WHERE trashed = 1 ORDER BY id DESC').fetchall()
        return jsonify([dict(r) for r in rows])
    finally:
        conn.close()

@app.route('/api/cards/<int:card_id>/restore', methods=['PUT'])
def restore_card(card_id):
    conn = get_db()
    try:
        card = conn.execute('SELECT * FROM cards WHERE id = ?', (card_id,)).fetchone()
        if not card:
            return jsonify({'error': 'card not found'}), 404
        col_check = conn.execute('SELECT id FROM columns WHERE id = ?', (card['column_id'],)).fetchone()
        if not col_check:
            first_col = conn.execute('SELECT id FROM columns ORDER BY order_index LIMIT 1').fetchone()
            if not first_col:
                return jsonify({'error': 'no columns available'}), 400
            new_col_id = first_col['id']
            max_order = conn.execute('SELECT COALESCE(MAX(order_index), 0) FROM cards WHERE column_id = ?', (new_col_id,)).fetchone()[0]
            conn.execute('UPDATE cards SET trashed = 0, column_id = ?, order_index = ? WHERE id = ?',
                         (new_col_id, max_order + 1, card_id))
        else:
            conn.execute('UPDATE cards SET trashed = 0 WHERE id = ?', (card_id,))
        conn.commit()
        return '', 204
    finally:
        conn.close()

@app.route('/api/cards/reorder', methods=['POST'])
def reorder_cards():
    data, err = get_json()
    if err:
        return jsonify({'error': err[0]}), err[1]
    if not data or not isinstance(data, list):
        return jsonify({'error': 'array of card objects is required'}), 400
    conn = get_db()
    try:
        for item in data:
            if not isinstance(item, dict) or 'id' not in item or 'column_id' not in item or 'order_index' not in item:
                return jsonify({'error': 'each item must have id, column_id, and order_index'}), 400
            conn.execute(
                'UPDATE cards SET column_id = ?, order_index = ? WHERE id = ?',
                (item['column_id'], item['order_index'], item['id'])
            )
        conn.commit()
        return '', 204
    finally:
        conn.close()

@app.route('/api/reset', methods=['POST'])
def reset_all():
    conn = get_db()
    try:
        conn.execute('DELETE FROM todos')
        conn.execute('DELETE FROM cards')
        conn.execute('DELETE FROM columns')
        conn.execute("INSERT INTO columns (title, order_index, background_color, accent_color, width, height, radius) VALUES ('A Fazer', 0, '#ffecb3', '#ffa726', 280, '', 12)")
        conn.execute("INSERT INTO columns (title, order_index, background_color, accent_color, width, height, radius) VALUES ('Em Andamento', 1, '#bbdefb', '#42a5f5', 280, '', 12)")
        conn.execute("INSERT INTO columns (title, order_index, background_color, accent_color, width, height, radius) VALUES ('Concluído', 2, '#c8e6c9', '#66bb6a', 280, '', 12)")
        conn.commit()
        return jsonify({'ok': True}), 200
    finally:
        conn.close()


@app.route('/api/export', methods=['GET'])
def export_board():
    conn = get_db()
    try:
        cols = [dict(r) for r in conn.execute('SELECT * FROM columns ORDER BY order_index').fetchall()]
        cards = [dict(r) for r in conn.execute('SELECT * FROM cards ORDER BY column_id, order_index').fetchall()]
        todos = [dict(r) for r in conn.execute('SELECT * FROM todos ORDER BY card_id, order_index').fetchall()]
        return jsonify({'version': 1, 'columns': cols, 'cards': cards, 'todos': todos})
    finally:
        conn.close()


@app.route('/api/import', methods=['POST'])
def import_board():
    data, err = get_json()
    if err:
        return jsonify({'error': err[0]}), err[1]
    if not data or not isinstance(data, dict):
        return jsonify({'error': 'invalid import payload'}), 400
    cols = data.get('columns')
    cards = data.get('cards')
    todos = data.get('todos')
    if not isinstance(cols, list) or not isinstance(cards, list) or not isinstance(todos, list):
        return jsonify({'error': 'columns, cards and todos must be arrays'}), 400
    conn = get_db()
    try:
        conn.execute('DELETE FROM todos')
        conn.execute('DELETE FROM cards')
        conn.execute('DELETE FROM columns')
        for c in cols:
            if not isinstance(c, dict):
                return jsonify({'error': 'invalid column'}), 400
            conn.execute(
                '''INSERT INTO columns (id, title, order_index, background_color, accent_color, width, height, radius, wip_limit)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (
                    c.get('id'),
                    str(c.get('title', '')).strip() or 'Column',
                    int(c.get('order_index', 0) or 0),
                    c.get('background_color', '#dfe1e6'),
                    c.get('accent_color', '#90a4ae'),
                    int(c.get('width', 280) or 280),
                    c.get('height', ''),
                    int(c.get('radius', 12) or 12),
                    int(c.get('wip_limit', 0) or 0),
                )
            )
        for card in cards:
            if not isinstance(card, dict):
                return jsonify({'error': 'invalid card'}), 400
            tags = card.get('tags', [])
            if isinstance(tags, str):
                try:
                    tags = json.loads(tags)
                except Exception:
                    tags = []
            if not isinstance(tags, list):
                tags = []
            attachments = card.get('attachments', [])
            if isinstance(attachments, str):
                try:
                    attachments = json.loads(attachments)
                except Exception:
                    attachments = []
            if not isinstance(attachments, list):
                attachments = []
            conn.execute(
                '''INSERT INTO cards (id, column_id, title, description, color, order_index, trashed, done, deadline, tags, archived, attachments)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (
                    card.get('id'),
                    card.get('column_id'),
                    str(card.get('title', '')),
                    card.get('description', ''),
                    card.get('color', '#ffffff'),
                    int(card.get('order_index', 0) or 0),
                    int(card.get('trashed', 0) or 0),
                    int(card.get('done', 0) or 0),
                    card.get('deadline'),
                    json.dumps(tags),
                    int(card.get('archived', 0) or 0),
                    json.dumps(attachments),
                )
            )
        for t in todos:
            if not isinstance(t, dict):
                return jsonify({'error': 'invalid todo'}), 400
            conn.execute(
                '''INSERT INTO todos (id, card_id, text, checked, order_index)
                   VALUES (?, ?, ?, ?, ?)''',
                (
                    t.get('id'),
                    t.get('card_id'),
                    str(t.get('text', '')),
                    int(t.get('checked', 0) or 0),
                    int(t.get('order_index', 0) or 0),
                )
            )
        conn.commit()
        return jsonify({'ok': True}), 200
    finally:
        conn.close()

@app.route('/api/cards/trash/clear', methods=['DELETE'])
def clear_trash():
    conn = get_db()
    try:
        conn.execute('DELETE FROM todos WHERE card_id IN (SELECT id FROM cards WHERE trashed = 1)')
        conn.execute('DELETE FROM cards WHERE trashed = 1')
        conn.commit()
        return '', 204
    finally:
        conn.close()

@app.route('/api/upload', methods=['POST'])
def upload_file():
    if 'file' not in request.files:
        return jsonify({'error': 'file is required'}), 400
    f = request.files['file']
    if not f or not f.filename:
        return jsonify({'error': 'file is required'}), 400
    filename = secure_filename(f.filename)
    if not filename:
        return jsonify({'error': 'invalid filename'}), 400
    mimetype = f.mimetype or mimetypes.guess_type(filename)[0] or 'application/octet-stream'
    if not is_upload_allowed(filename, mimetype):
        return jsonify({'error': 'file type not allowed'}), 400
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    stored = f"{uuid.uuid4().hex}_{filename}"
    path = os.path.join(UPLOAD_DIR, stored)
    f.save(path)
    size = os.path.getsize(path)
    return jsonify({
        'id': uuid.uuid4().hex,
        'type': 'file',
        'name': filename,
        'url': f'/api/uploads/{stored}',
        'filename': stored,
        'mime': mimetype,
        'size': size,
    }), 201


@app.route('/api/uploads/<path:filename>', methods=['GET'])
def get_upload(filename):
    safe = os.path.basename(filename)
    return send_from_directory(UPLOAD_DIR, safe, as_attachment=False)


@app.route('/health')
def health():
    return 'OK'

init_db()

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False)
