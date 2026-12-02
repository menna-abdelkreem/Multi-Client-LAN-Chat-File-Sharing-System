
from protocol import encode_message, decode_message

message = {
    "type": "chat",
    "message": "Hello everyone",
    "sender": "Menna"
}
encoded = encode_message(message)

print("Encoded:")
print(encoded)

decoded = decode_message(encoded.decode("utf-8").strip())

print("\nDecoded:")
print(decoded)

print("\nMessage type:", decoded["type"])
print("Message content:", decoded["message"])
