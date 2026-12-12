"""Адміністрування користувачів з командного рядка.

docker compose exec kanban python manage.py create-user alice
docker compose exec kanban python manage.py set-password alice
docker compose exec kanban python manage.py delete-user alice
docker compose exec kanban python manage.py list-users
"""
import argparse
import getpass
import sqlite3
import sys

import storage
from db import db, init_db
from security import hash_password, validate_password, validate_username


def ask_password() -> str:
    p1 = getpass.getpass("Пароль: ")
    if p1 != getpass.getpass("Повторіть пароль: "):
        sys.exit("Паролі не збігаються")
    validate_password(p1)
    return p1


def create_user(a):
    validate_username(a.username)
    pw_hash = hash_password(ask_password())
    try:
        with db(write=True) as c:
            uid = c.execute("INSERT INTO users(username,password_hash,created_at) VALUES(?,?,?)",
                            (a.username, pw_hash, storage.now())).lastrowid
            storage.create_default_columns(c, uid)
    except sqlite3.IntegrityError:
        sys.exit("Такий користувач уже існує")
    print(f"Користувача {a.username} створено")


def set_password(a):
    pw_hash = hash_password(ask_password())
    with db(write=True) as c:
        row = c.execute("SELECT id FROM users WHERE username=?", (a.username,)).fetchone()
        if not row:
            sys.exit("Користувача не знайдено")
        c.execute("UPDATE users SET password_hash=? WHERE id=?", (pw_hash, row["id"]))
        c.execute("DELETE FROM sessions WHERE user_id=?", (row["id"],))
    print("Пароль змінено, усі сесії завершено")


def delete_user(a):
    if input(f"Видалити {a.username} разом з усіма його завданнями? [y/N] ").lower() != "y":
        return
    with db(write=True) as c:
        n = c.execute("DELETE FROM users WHERE username=?", (a.username,)).rowcount
    print("Видалено" if n else "Користувача не знайдено")


def list_users(a):
    with db() as c:
        for r in c.execute("SELECT u.username, u.created_at, "
                           "(SELECT COUNT(*) FROM tasks t WHERE t.user_id=u.id) AS tasks "
                           "FROM users u ORDER BY u.id"):
            print(f"{r['username']:<32} {r['created_at']}  завдань: {r['tasks']}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn in (("create-user", create_user), ("set-password", set_password), ("delete-user", delete_user)):
        sp = sub.add_parser(name)
        sp.add_argument("username")
        sp.set_defaults(fn=fn)
    sub.add_parser("list-users").set_defaults(fn=list_users)
    a = p.parse_args()
    init_db()
    try:
        a.fn(a)
    except ValueError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
