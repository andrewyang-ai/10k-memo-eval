from .chat import ChatAdapter


class Adapter(ChatAdapter):
    def __init__(self, key):
        super().__init__(key, "https://api.deepseek.com")
