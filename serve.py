from fastapi import FastAPI
from fastapi.responses import HTMLResponse
import sqlite3

app = FastAPI()
conn = sqlite3.connect('file:index.db?mode=ro', uri=True)
conn.row_factory = sqlite3.Row


@app.get("/", response_class=HTMLResponse)
async def index():
    return """
    <html>
    <head>
        <style>
            table { border-collapse: collapse; }
            td, th { border: 1px solid #ccc; padding: 8px; }
            .size { text-align: right; }
            .name { max-width: 600px; }
            .server { max-width: 100px; }
            .overflow { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
            button { cursor: pointer; }
            input#query { width: 500px; }
        </style>
        <title>Campus Samba Search</title>
    </head>
    <body>
        <h1>File Search</h1>
        <p>Search has full FTS5 support. Examples:
        <pre>mr robot AND (avi OR mp4 OR mkv)</pre>
        <pre>brooklyn NOT (jpg OR nfo OR metathumb OR xml)</pre>
        </p>
        <input id="query" placeholder="Search...">
        <div id="status"></div>
        <div id="results"></div>
        <script>
            let timer;
            let lastTotal = 0;
            let lastLimit = 0;
            const input = document.getElementById('query');
            const status = document.getElementById('status');
            const results = document.getElementById('results');

            input.addEventListener('keydown', e => {
                if (e.key === 'Enter') {
                    clearTimeout(timer);
                    doSearch();
                }
            });

            input.addEventListener('input', () => {
                clearTimeout(timer);
                timer = setTimeout(doSearch, 500);
            });

            function formatSize(bytes) {
                if (bytes >= 1e9) return (bytes / 1e9).toFixed(2) + ' GB';
                if (bytes >= 1e6) return (bytes / 1e6).toFixed(2) + ' MB';
                if (bytes >= 1e3) return (bytes / 1e3).toFixed(2) + ' KB';
                return bytes + ' B';
            }

            async function doSearch() {
                const q = input.value.trim();
                if (!q) {
                    results.innerHTML = '';
                    status.textContent = '';
                    return;
                }
                const res = await fetch(`/search/${encodeURIComponent(q + '*')}`);
                const data = await res.json();
                lastTotal = data.total;
                lastLimit = data.results.length;

                let html = '<table><tr><th>Server</th><th>Name</th><th>Size</th><th>URI</th></tr>';
                for (const f of data.results) {
                    html += `<tr>
                        <td class="server overflow" title="${f.host}">${f.host}</td>
                        <td class="name overflow" title="${f.name}">${f.name}</td>
                        <td class="size">${formatSize(f.size)}</td>
                        <td title="${f.uri}"><button onclick="copyUri('${f.uri.replace(/'/g, "\\'")}')">Copy</button></td>
                    </tr>`;
                }
                html += '</table>';
                results.innerHTML = html;

                status.textContent = lastTotal > lastLimit
                    ? `Showing ${lastLimit} of ${lastTotal} results`
                    : `${lastTotal} results`;
            }

            async function copyUri(uri) {
                await navigator.clipboard.writeText(uri);
            }
        </script>
    </body>
    </html>
    """


@app.get('/servers')
async def servers():
    cursor = conn.execute("SELECT id, host FROM servers;")
    return cursor.fetchall()


@app.get('/browse/{server}/{file_path:path}')
async def browse(server: str, file_path: str):
    pass


@app.get("/search/{query}")
async def search(query: str, skip: int = 0, limit: int = 500):
    cursor = conn.execute("""
        SELECT COUNT(*) FROM files_fts
        WHERE files_fts MATCH ?
    """, (query,))
    total = cursor.fetchone()[0]

    cursor = conn.execute("""
        SELECT f.id, f.name, f.uri, f.size, s.host FROM files_fts
        JOIN files f ON files_fts.rowid = f.id
        JOIN servers s ON f.server_id = s.id
        WHERE files_fts MATCH ?
        ORDER BY f.name
        LIMIT ? OFFSET ?
    """, (query, limit, skip))
    results = cursor.fetchall()

    return {
        'total': total,
        'results': results
    }


@app.get("/file/{file_id}")
async def file(file_id: int):
    cursor = conn.execute("""
        SELECT f.name, f.uri, f.size, f.last_crawled, s.host as server
        --    (SELECT GROUP_CONCAT(atime) FROM file_atimes WHERE file_id = f.id) as atimes,
        --    (SELECT GROUP_CONCAT(mtime) FROM file_mtimes WHERE file_id = f.id) as mtimes
        from files f
        JOIN servers s ON f.server_id = s.id
        WHERE f.id = ?
    """, (file_id,))
    row = cursor.fetchone()
    if not row:
        return {}

    cursor = conn.execute("SELECT atime FROM file_atimes WHERE file_id = ?", (file_id,))
    atimes = [row['atime'] for row in cursor.fetchall()]

    cursor = conn.execute("SELECT mtime FROM file_mtimes WHERE file_id = ?", (file_id,))
    mtimes = [row['mtime'] for row in cursor.fetchall()]

    return {
        **row,
        'atimes': atimes,
        'mtimes': mtimes,
    }
