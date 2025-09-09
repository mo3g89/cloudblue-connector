

class Cleaner:
    def __init__(self, client):
        self.client = client

    def process_cleanup(self):
        self.client.process_cleanup()
