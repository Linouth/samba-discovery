import os
import sys
import smbc
from itertools import islice, batched
from dataclasses import dataclass
import sqlite3
from typing import Sequence

if len(sys.argv) < 2:
    print(f'Usage: {sys.argv[0]} <smb_share>')
smb_uri = sys.argv[1]

DIR_TYPES = [3, 7]
FILE_TYPE = 8
BLACKLIST = ['.', '..']
DB_PATH = "index.db"

ctx = smbc.Context()  # type: ignore[attr-defined]
ctx.optionNoAutoAnonymousLogin = True

@dataclass
class FileEntry:
    name: str
    uri: str
    size: int
    last_access: int
    last_modified: int

def traverse(ctx, uri):
    print(f'Opening {uri}')

    try:
        entries = ctx.opendir(uri).getdents()
        for e in entries:
            if e.name in BLACKLIST:
                continue

            new_uri = os.path.join(uri, e.name)
            if e.smbc_type in DIR_TYPES:
                yield from traverse(ctx, new_uri)
            elif e.smbc_type == FILE_TYPE:
                try:
                    fp = ctx.open(new_uri)
                    fstat = fp.fstat()
                    fp.close()
                except ValueError as err:
                    print(f"{err} - {e}")
                    continue
                except smbc.NoEntryError:  # type: ignore
                    print(f"File not found? {new_uri}")
                    continue
                except Exception as err:
                    print(f"Error: {err} - {e}")
                    raise

                yield FileEntry(
                    name=e.name,
                    uri=new_uri,
                    size=fstat[6],
                    last_access=fstat[7],
                    last_modified=fstat[8],
                )
            else:
                print(f'Un-traversed smbc_type: {e}')
    except smbc.PermissionError:  # type: ignore
        print(f'No permission: {uri}')
    except smbc.NoEntryError:  # type: ignore
        print(f"Not found? {uri}")
        raise


def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS servers (
            id INTEGER PRIMARY KEY,
            host TEXT NOT NULL
        );
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS files (
            id INTEGER PRIMARY KEY,
            server_id INTEGER NOT NULL REFERENCES servers(id),
            name TEXT NOT NULL,
            uri TEXT NOT NULL,  -- full SMB path
            size INTEGER,
            last_crawled TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE(server_id, uri)
        );
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS file_atimes (
            file_id INTEGER NOT NULL REFERENCES files(id),
            atime INTEGER NOT NULL,
            UNIQUE(file_id, atime)
        );
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS file_mtimes (
            file_id INTEGER NOT NULL REFERENCES files(id),
            mtime INTEGER NOT NULL,
            UNIQUE(file_id, mtime)
        );
    """)

    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5(
            name,
            content='files',
            content_rowid='id',
            tokenize='unicode61'
        );
    """)

    conn.commit()
    return conn


def index_file(conn, entry: FileEntry) -> tuple[int, bool]:
    server_id = _get_or_create_server(conn, entry.uri)
    file_id, is_new = _update_or_insert_file(conn, entry, server_id)
    _insert_timestamps(conn, file_id, entry.last_access, entry.last_modified)

    # Update FTS5 table
    if is_new:
        conn.execute(
            "INSERT INTO files_fts(rowid, name) VALUES (?, ?)",
            (file_id, entry.name)
        )
    return file_id, is_new


def index_files(conn, entries: Sequence[FileEntry]):
    new_files = []
    for entry in entries:
        file_id, is_new = index_file(conn, entry)
        if is_new:
            new_files.append((file_id, entry.name))
    conn.commit()


def _get_or_create_server(conn, uri: str) -> int:
    host = uri.split('/', 3)[2]
    cursor = conn.execute("SELECT id FROM servers WHERE host = ?", (host,))
    row = cursor.fetchone()

    if row:
        return row[0]

    cursor = conn.execute("INSERT INTO servers (host) VALUES (?)", (host,))
    return cursor.lastrowid


def _update_or_insert_file(conn, entry: FileEntry, server_id: int) -> tuple[int, bool]:
    cursor = conn.execute(
        "SELECT id FROM files WHERE server_id = ? AND uri = ?",
        (server_id, entry.uri)
    )
    row = cursor.fetchone()

    if row:
        conn.execute(
            "UPDATE files SET size = ?, last_crawled = datetime('now') WHERE id = ?",
            (entry.size, row[0])
        )
        return row[0], False

    cursor = conn.execute(
        "INSERT INTO files (server_id, name, uri, size) VALUES (?, ?, ?, ?)",
        (server_id, entry.name, entry.uri, entry.size)
    )
    return cursor.lastrowid, True


def _insert_timestamps(conn, file_id: int, atime: int, mtime: int):
    conn.execute(
        "INSERT OR IGNORE INTO file_atimes (file_id, atime) VALUES (?, ?)",
        (file_id, atime)
    )
    conn.execute(
        "INSERT OR IGNORE INTO file_mtimes (file_id, mtime) VALUES (?, ?)",
        (file_id, mtime)
    )


def main():
    conn = init_db()

    gen = batched(traverse(ctx, smb_uri), 100)
    # for p in islice(gen, 10):
    for i, p in enumerate(gen):
        print((i+1) * 100, 'entries fetched')
        index_files(conn, p)


if __name__ == '__main__':
    main()


# FILES = ['kaasufo.txt', 'klara.txt', 'pizza.txt', 'stroopwafel.txt', 'univac.txt']
# conn = init_db()
# for file in FILES:
#     with open(file, 'r') as f:
#         entries = [ eval(line) for line in f if line.startswith('FileEntry') ]
#
#         for p in batched(entries, 500):
#             index_files(conn, p)
