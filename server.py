#!/usr/bin/env python3
import http.server
import socketserver
import sqlite3
import json
import random
import os
import urllib.parse

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'songs.db')


def process_genre_tags(genre_str):
    if not genre_str:
        return None
    tags = [tag.strip() for tag in genre_str.split(',')]
    tags = [tag for tag in tags if tag]
    return ','.join(tags) if tags else None


def parse_genre_tags(genre_str):
    if not genre_str:
        return []
    return [tag for tag in genre_str.split(',') if tag]


def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS songs
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  title TEXT NOT NULL,
                  artist TEXT,
                  album TEXT,
                  genre TEXT,
                  rating INTEGER CHECK(rating BETWEEN 1 AND 5),
                  note TEXT,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    conn.commit()
    conn.close()


def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


class RequestHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == '/':
            self.path = '/index.html'
            return http.server.SimpleHTTPRequestHandler.do_GET(self)

        elif path == '/api/songs':
            query = urllib.parse.parse_qs(parsed.query)
            genre_filter = query.get('genre', [None])[0]
            sort = query.get('sort', [None])[0]

            conn = get_db_connection()
            c = conn.cursor()

            sql = 'SELECT * FROM songs'
            params = []
            if genre_filter:
                sql += " WHERE ','||genre||',' LIKE ?"
                params.append(f'%,{genre_filter},%')
            if sort == 'rating':
                sql += ' ORDER BY rating DESC, created_at DESC'
            elif sort == 'rating_asc':
                sql += ' ORDER BY rating ASC, created_at DESC'
            else:
                sql += ' ORDER BY created_at DESC'

            c.execute(sql, params)
            songs = [dict(row) for row in c.fetchall()]
            conn.close()

            self.send_json(200, songs)

        elif path == '/api/genres':
            conn = get_db_connection()
            c = conn.cursor()
            c.execute('SELECT DISTINCT genre FROM songs WHERE genre IS NOT NULL AND genre != "" ORDER BY genre')
            genre_rows = c.fetchall()
            conn.close()
            all_tags = set()
            for row in genre_rows:
                tags = parse_genre_tags(row['genre'])
                all_tags.update(tags)
            genres = sorted(all_tags)
            self.send_json(200, genres)

        elif path == '/api/recommend':
            conn = get_db_connection()
            c = conn.cursor()
            c.execute('SELECT * FROM songs WHERE rating >= 4')
            songs = [dict(row) for row in c.fetchall()]
            conn.close()

            if not songs:
                self.send_json(200, {
                    'song': None,
                    'message': '还没有评分4分以上的歌曲，快去添加吧'
                })
                return

            song = random.choice(songs)
            self.send_json(200, {
                'song': song,
                'message': None
            })

        elif path == '/api/stats':
            conn = get_db_connection()
            c = conn.cursor()

            c.execute('SELECT COUNT(*) as count FROM songs')
            total = c.fetchone()['count']

            c.execute('SELECT AVG(rating) as avg_rating FROM songs WHERE rating IS NOT NULL')
            avg_rating = c.fetchone()['avg_rating']
            avg_rating = round(avg_rating, 2) if avg_rating else 0

            c.execute('SELECT genre FROM songs WHERE genre IS NOT NULL AND genre != ""')
            genre_rows = c.fetchall()
            genre_count = {}
            for row in genre_rows:
                tags = parse_genre_tags(row['genre'])
                for tag in tags:
                    genre_count[tag] = genre_count.get(tag, 0) + 1
            genre_dist = [{'genre': k, 'count': v} for k, v in sorted(genre_count.items(), key=lambda x: x[1], reverse=True)]

            conn.close()

            stats = {
                'total': total,
                'avg_rating': avg_rating,
                'genre_dist': genre_dist
            }
            self.send_json(200, stats)

        else:
            return http.server.SimpleHTTPRequestHandler.do_GET(self)

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == '/api/songs':
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            data = json.loads(post_data.decode('utf-8'))

            title = data.get('title', '').strip()
            if not title:
                self.send_json(400, {'error': '歌名不能为空'})
                return

            rating = data.get('rating')
            if rating is not None:
                try:
                    rating = int(rating)
                    if rating < 1 or rating > 5:
                        raise ValueError
                except (ValueError, TypeError):
                    self.send_json(400, {'error': '评分必须在1-5之间'})
                    return

            conn = get_db_connection()
            c = conn.cursor()
            processed_genre = process_genre_tags(data.get('genre', ''))
            c.execute('''INSERT INTO songs (title, artist, album, genre, rating, note)
                         VALUES (?, ?, ?, ?, ?, ?)''',
                      (title,
                       data.get('artist', '').strip() or None,
                       data.get('album', '').strip() or None,
                       processed_genre,
                       rating,
                       data.get('note', '').strip() or None))
            conn.commit()
            song_id = c.lastrowid
            c.execute('SELECT * FROM songs WHERE id = ?', (song_id,))
            song = dict(c.fetchone())
            conn.close()

            self.send_json(201, song)

        elif path == '/api/songs/delete':
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            data = json.loads(post_data.decode('utf-8'))
            song_id = data.get('id')

            if not song_id:
                self.send_json(400, {'error': '缺少歌曲ID'})
                return

            conn = get_db_connection()
            c = conn.cursor()
            c.execute('DELETE FROM songs WHERE id = ?', (song_id,))
            conn.commit()
            conn.close()

            self.send_json(200, {'success': True})

        else:
            self.send_json(404, {'error': 'Not Found'})

    def send_json(self, status, data):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode('utf-8'))

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        super().end_headers()


if __name__ == '__main__':
    init_db()
    PORT = 8080
    with socketserver.TCPServer(('localhost', PORT), RequestHandler) as httpd:
        print(f'歌单管理工具已启动: http://localhost:{PORT}')
        print('按 Ctrl+C 停止服务器')
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print('\n服务器已停止')
            httpd.shutdown()
