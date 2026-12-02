import socket
from protocol import encode_message, decode_message

HOST = "127.0.0.1"
PORT = 5000

buffer = b""


def receive_message(sock):
    global buffer

    while b"\n" not in buffer:
        data = sock.recv(1024)

        if not data:
            raise ConnectionError("Server disconnected")

        buffer += data

    raw_message, buffer = buffer.split(b"\n", 1)

    return decode_message(raw_message.decode("utf-8"))


def receive_until(sock, expected_type):
    while True:
        response = receive_message(sock)

        print("Received:", response)

        if response.get("type") == expected_type:
            return response


def send_request(sock, message, expected_type):
    sock.sendall(encode_message(message))
    return receive_until(sock, expected_type)


with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:

    client.connect((HOST, PORT))
    print("Connected to Mimo Server!")

    login_response = send_request(client, {
        "type": "login",
        "email": "menna@test.com",
        "password": "Mimo12345"
    }, "login_response")

    print("\nLogin successful:", login_response["success"])

    # Chat
    chat_response = send_request(client, {
        "type": "chat",
        "message": "Hello from Mimo!"
    }, "chat")

    print("\nChat test successful!")
    print("Sender:", chat_response["sender"])
    print("Message:", chat_response["message"])