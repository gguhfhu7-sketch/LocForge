
from core.formats.txt_parser import TXTParser


class FileManager:

    def __init__(self):
        self.parser = TXTParser()
        self.current_file = None
        self.confirmed = False

    def load_file(self, file_path):
        result = self.parser.read_file(file_path)

        self.current_file = result
        self.confirmed = False

        metadata = result["metadata"]

        return {
            "success": True,
            "content": result["content"],
            "lines": result["lines"],
            "metadata": {
                "name": metadata.name,
                "size": metadata.size,
                "line_count": metadata.line_count,
                "encoding": metadata.encoding,
                "newline": metadata.newline,
                "has_final_newline": metadata.has_final_newline
            }
        }

    def confirm_file(self):
        if self.current_file is None:
            raise ValueError("No file has been loaded.")

        self.confirmed = True
        return True

    def is_confirmed(self):
        return self.confirmed

    def get_current_file(self):
        return self.current_file

    def get_original_bytes(self):
        if self.current_file is None:
            return None

        return self.current_file["original_bytes"]

    def clear(self):
        self.current_file = None
        self.confirmed = False
