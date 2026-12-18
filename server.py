"""
server.py — бэкенд чата для SberTandem
Запуск: python server.py
Открыть: http://localhost:5000
"""

from flask import Flask, request, jsonify, send_from_directory
from flask_socketio import SocketIO, emit
from flask_cors import CORS
import sqlite3
import hashlib
import os
from datetime import datetime

app = Flask(__name__, static_folder='.')
CORS(app)  # Разрешаем запросы с любого источника
socketio = SocketIO(app, cors_allowed_origins="*")

DB_FILE = "chat.db"

# ==================== БАЗА ДАННЫХ ====================
def get_db():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            login TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            profile_json TEXT DEFAULT '{}'
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            from_email TEXT NOT NULL,
            to_email TEXT NOT NULL,
            text TEXT NOT NULL,
            created_at TEXT NOT NULL,
            read INTEGER DEFAULT 0,
            FOREIGN KEY (from_email) REFERENCES users(email),
            FOREIGN KEY (to_email) REFERENCES users(email)
        )
    """)
    conn.commit()
    conn.close()

def hash_pwd(password):
    return hashlib.sha256(password.encode()).hexdigest()

# ==================== REST API ====================
@app.route('/')
def index():
    return send_from_directory('.', 'index.html')

@app.route('/api/register', methods=['POST'])
def register():
    data = request.json
    login, email, password = data['login'], data['email'], data['password']
    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO users (login, email, password_hash) VALUES (?, ?, ?)",
            (login, email, hash_pwd(password))
        )
        conn.commit()
        return jsonify({"success": True, "message": "Регистрация успешна"})
    except sqlite3.IntegrityError:
        return jsonify({"success": False, "message": "Логин или email занят"}), 400
    finally:
        conn.close()

@app.route('/api/login', methods=['POST'])
def login():
    data = request.json
    email, password = data['email'], data['password']
    conn = get_db()
    user = conn.execute(
        "SELECT * FROM users WHERE email=? AND password_hash=?",
        (email, hash_pwd(password))
    ).fetchone()
    conn.close()
    if user:
        return jsonify({"success": True, "user": dict(user)})
    return jsonify({"success": False, "message": "Неверный email или пароль"}), 401

@app.route('/api/users', methods=['GET'])
def get_users():
    conn = get_db()
    users = conn.execute("SELECT id, login, email, profile_json FROM users").fetchall()
    conn.close()
    return jsonify([dict(u) for u in users])

@app.route('/api/messages/<other_email>', methods=['GET'])
def get_messages(other_email):
    """Получить переписку с другим пользователем."""
    my_email = request.headers.get('X-User-Email')
    if not my_email:
        return jsonify([])
    
    conn = get_db()
    messages = conn.execute("""
        SELECT * FROM messages 
        WHERE (from_email=? AND to_email=?) OR (from_email=? AND to_email=?)
        ORDER BY created_at ASC
    """, (my_email, other_email, other_email, my_email)).fetchall()
    
    # Помечаем входящие как прочитанные
    conn.execute("""
        UPDATE messages SET read=1 
        WHERE from_email=? AND to_email=? AND read=0
    """, (other_email, my_email))
    conn.commit()
    conn.close()
    
    return jsonify([dict(m) for m in messages])

@app.route('/api/messages', methods=['POST'])
def send_message():
    """Отправить сообщение."""
    data = request.json
    from_email = data['from_email']
    to_email = data['to_email']
    text = data['text']
    
    conn = get_db()
    conn.execute(
        "INSERT INTO messages (from_email, to_email, text, created_at) VALUES (?, ?, ?, ?)",
        (from_email, to_email, text, datetime.now().isoformat())
    )
    conn.commit()
    conn.close()
    
    # Отправляем через WebSocket получателю (если он онлайн)
    socketio.emit('new_message', {
        'from': from_email,
        'to': to_email,
        'text': text,
        'time': datetime.now().isoformat()
    }, room=to_email)
    
    return jsonify({"success": True})

@app.route('/api/unread_count', methods=['GET'])
def unread_count():
    """Счётчик непрочитанных сообщений."""
    email = request.headers.get('X-User-Email')
    if not email:
        return jsonify({"count": 0})
    conn = get_db()
    count = conn.execute(
        "SELECT COUNT(*) FROM messages WHERE to_email=? AND read=0", (email,)
    ).fetchone()[0]
    conn.close()
    return jsonify({"count": count})

# ==================== WEBSOCKET ====================
@socketio.on('connect')
def on_connect():
    """Клиент подключился — подписываем на его email."""
    email = request.args.get('email')
    if email:
        socketio.join_room(email)
        print(f"✅ {email} подключился")

@socketio.on('disconnect')
def on_disconnect():
    email = request.args.get('email')
    if email:
        print(f"❌ {email} отключился")

# ==================== ЗАПУСК ====================
if __name__ == '__main__':
    init_db()
    print("=" * 60)
    print("💬 SberTandem Chat Server")
    print("🌐 Откройте: http://localhost:5000")
    print("=" * 60)
    socketio.run(app, debug=True, port=5000, allow_unsafe_werkzeug=True)