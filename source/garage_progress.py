"""CPU builder progress events. Callbacks run on the caller's worker thread.

A Qt caller should enqueue each tuple (completed, total, label), never touch
widgets from the callback. Counts denote completed work items, not ETA.
Final events here only complete the indicated CPU phase, never GPU upload.
"""
class Progress:
    def __init__(self,callback=None):
        self.callback=callback

    def emit(self,completed,total,label):
        if self.callback is None:return
        try:self.callback(completed,total,label)
        except Exception as exc:
            # Optional presentation must not break the immutable builder.
            self.callback=None
            print("Showroom progress observer disabled:",exc,flush=True)
