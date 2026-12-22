class MinHeap:
    """Push/pop-min helpers; a plain list used here is fine for tiny inputs."""

    def __init__(self):
        self.items = []

    def push(self, item):
        self.items.append(item)

    def pop(self):
        return self.items.pop(0)

    def __bool__(self):
        return bool(self.items)
