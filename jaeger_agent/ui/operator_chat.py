"""Chat queue controls; the primary worker and existing loop still own execution."""
from .operator_state import BusyError


def queue_snapshot(self):
    rows = []
    for rid, cancel in self.requests.items():
        task = self.store.task_by_id(rid)
        if task and task['session'] == self.session and task['kind'] == 'primary' and task['status'] == 'queued' and not cancel.is_set():
            rows.append({'id': rid, 'text': task['task'], 'delivery': 'steering' if rid in self.chat_steers else 'queued'})
    return rows


def _session(self, session):
    if session != self.session:
        raise BusyError('The conversation changed in another window. Review it before sending.')


def _queued(self, rid):
    task = self.store.task_by_id(rid)
    if not task or task['session'] != self.session or task['kind'] != 'primary':
        raise ValueError('Queued message not found')
    if task['status'] != 'queued' or rid not in self.requests or self.requests[rid].is_set():
        raise BusyError('This message has already started or was removed')
    return task


def update(self, values):
    with self.lock:
        _session(self, values.get('session'))
        rid, action = values.get('id'), values.get('action')
        task = _queued(self, rid)
        if rid in self.chat_steers:
            raise BusyError('This message is already offered to the current turn')
        if action == 'remove':
            self.requests[rid].set()
        elif action == 'edit':
            text = values.get('text')
            if not isinstance(text, str) or not 1 <= len(text.strip()) <= 16000:
                raise ValueError('Send 1–16000 characters')
            if not self.store.edit_queued_task(rid, self.session, text.strip()):
                raise BusyError('This message has already started')
        elif action == 'steer':
            return steer(self, {'session': self.session, 'id': rid, 'text': task['task']})
        else:
            raise ValueError('Unknown queue action')
    self.emit('queue')
    return {'ok': True}


def steer(self, values):
    """Keep the message queued until the loop acknowledges using it exactly once."""
    with self.lock:
        _session(self, values.get('session'))
        rid = values.get('id')
        if rid:
            task = _queued(self, rid)
            text = task['task']
        else:
            text = values.get('text')
            rid = self.submit(text, session=self.session)['request_id']
        if rid in self.chat_steers:
            raise BusyError('This message is already offered to the current turn')
        parent = self.current_request
        active = self.store.task_by_id(parent)
        method = getattr(self.runtime, 'steer_with_receipt', None)
        if not active or active['kind'] != 'primary' or active['status'] != 'running' or not callable(method):
            return {'ok': True, 'request_id': rid, 'delivery': 'queued'}
        session = self.session
        self.chat_steers.add(rid)
        def applied():
            with self.lock:
                cancel = self.requests.get(rid)
                if cancel is not None:
                    cancel.set()
                self.chat_steers.discard(rid)
                self.store.task(rid, 'operator', text, 'steered', f'Applied to {parent}')
                self.emit('steer', text, {'phase': 'applied', 'request_id': parent, 'session': session})
                self.emit('queue')
        if not method(text, session_key=session, on_applied=applied):
            self.chat_steers.discard(rid)
            return {'ok': True, 'request_id': rid, 'delivery': 'queued'}
        self.emit('queue')
        return {'ok': True, 'request_id': rid, 'delivery': 'steering'}
