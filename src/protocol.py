import json
def encode_message(data):
    """
    Convert a Python dicyionary into JSON bytes and add a newline delimeter.
    """
    json_data = json.dumps(data, ensure_ascii=False)
    return (json_data + "\n").encode("utf-8")
def decode_message(data):
    """
    Convert JSON bytes into a Python dictionary.
    """
    return json.loads(data)