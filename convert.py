"""Offline converter for the documented ZIP and legacy Anki sample format."""
import argparse
import base64
import io
import json
import re
import sqlite3
import zipfile
from pathlib import Path

from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad

MARK = re.compile(r'≯#([A-Za-z0-9+/]+={0,2})#≮')


def decrypt(data, params):
    key, iv = (bytes.fromhex(params[x]) for x in ('key_hex', 'iv_hex'))
    if len(key) != 32 or len(iv) != 16 or not data or len(data) % 16:
        raise ValueError('Expected AES-256 key, 16-byte IV and aligned ciphertext')
    return unpad(AES.new(key, AES.MODE_CBC, iv).decrypt(data), 16)


def fields(text, params):
    def replace(m):
        value = decrypt(base64.b64decode(m[1], validate=True), params).decode('utf-8')
        if '\x00' in value or '\x1f' in value:
            raise ValueError('Unexpected field delimiter in plaintext')
        return value
    result = MARK.sub(replace, text)
    if '≯#' in result or '#≮' in result:
        raise ValueError('Unresolved protected field marker')
    return result


def convert(raw, params):
    if 'outer' in params:
        raw = decrypt(raw, params['outer'])
    with zipfile.ZipFile(io.BytesIO(raw)) as src:
        names = src.namelist()
        if len(names) != len(set(names)) or 'media' not in names or src.testzip() is not None:
            raise ValueError('Invalid Anki ZIP')
        entries = [n for n in ('collection.anki21', 'collection.anki2') if n in names]
        if not entries or 'collection.anki21b' in names:
            raise ValueError('Only legacy Anki SQLite packages are supported')
        name = entries[0]
        blob = src.read(name)
        if not blob.startswith(b'SQLite format 3\0'):
            raise ValueError('Invalid SQLite header')
        with sqlite3.connect(':memory:') as db:
            db.deserialize(blob[:18] + b'\1\1' + blob[20:])
            db.execute('PRAGMA trusted_schema=OFF')
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='trigger'").fetchone():
                raise ValueError('Unexpected database trigger')
            for nid, flds, sfld in db.execute('SELECT id,flds,sfld FROM notes').fetchall():
                if not any(x in str(flds)+str(sfld) for x in ('≯#', '#≮')):
                    continue
                if 'field' not in params:
                    raise ValueError('Protected fields require separate field parameters')
                updated = '\x1f'.join(fields(x, params['field']) for x in flds.split('\x1f'))
                db.execute('UPDATE notes SET flds=?,sfld=? WHERE id=?',
                           (updated, fields(sfld, params['field']) if isinstance(sfld, str) else sfld, nid))
            db.commit()
            if db.execute('PRAGMA integrity_check').fetchone() != ('ok',):
                raise ValueError('SQLite integrity check failed')
            result = db.serialize()
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as dst:
            for entry in names:
                dst.writestr(entry, result if entry == name else src.read(entry))
    return out.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--params', type=Path, help='Local JSON with outer and/or field key_hex and iv_hex')
    args = parser.parse_args()
    try:
        params = json.loads(args.params.read_text(encoding='utf-8')) if args.params else {}
        result = convert(args.input.read_bytes(), params)
        with args.output.open('xb') as out:
            out.write(result)
    except (OSError, KeyError, TypeError, ValueError, sqlite3.Error, zipfile.BadZipFile):
        parser.exit(1, 'Conversion failed: check package format, offline parameters and output path.\n')


if __name__ == '__main__':
    main()
