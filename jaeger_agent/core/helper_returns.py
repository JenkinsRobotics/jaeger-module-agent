"""Durable asynchronous result delivery; completion survives an app restart."""
import json


class HelperReturns:
    def __init__(self, store):
        self.store = store
        with store._lock, store.db:
            store.db.execute('''CREATE TABLE IF NOT EXISTS helper_returns(
                helper TEXT PRIMARY KEY, parent TEXT NOT NULL, context TEXT NOT NULL,
                request TEXT NOT NULL DEFAULT '')''')

    def add(self, helper, parent, context):
        with self.store._lock, self.store.db:
            self.store.db.execute('INSERT OR IGNORE INTO helper_returns(helper,parent,context) VALUES (?,?,?)',
                                  (helper, parent, json.dumps(context or {})))

    def pending(self):
        with self.store._lock:
            return [dict(row) for row in self.store.db.execute("SELECT * FROM helper_returns WHERE request='' LIMIT 100")]

    def claim(self, helper, request):
        with self.store._lock, self.store.db:
            return self.store.db.execute("UPDATE helper_returns SET request=? WHERE helper=? AND request=''",
                                         (request, helper)).rowcount == 1
