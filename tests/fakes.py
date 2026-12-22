from datetime import datetime

from shotferry.models import Device, MediaFile

STAMP = datetime(2024, 7, 15, 18, 32, 10).timestamp()


class FakeSource:
    parallel = 1

    def __init__(self, contents, device_id="iphone:FAKE-1", short=()):
        self.device = Device(device_id, "iphone", "Fake phone")
        self.contents = dict(contents)  # "folder/name" -> bytes
        self.short = set(short)
        self.hook = None

    def files(self):
        return [
            MediaFile(path.rpartition("/")[0], path.rpartition("/")[2], len(data), STAMP)
            for path, data in self.contents.items()
        ]

    def scan(self, progress, cancelled):
        progress(len(self.contents))
        return self.files()

    def read(self, file):
        data = self.contents[file.path]
        if file.path in self.short:
            data = data[:-1]
        for i in range(0, len(data), 4):
            if self.hook:
                self.hook(file, i)
            yield data[i : i + 4]

    def close(self):
        pass
