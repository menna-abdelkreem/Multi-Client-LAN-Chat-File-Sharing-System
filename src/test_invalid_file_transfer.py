import socket
import json

HOST = "127.0.0.1"
PORT = 5000

EMAIL = "menna@test.com"
PASSWORD = "Mimo12345"


def encode_message(data):
    return (json.dumps(data) + "\n").encode("utf-8")


class TestClient:

    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.settimeout(5)
        self.buffer = b""

    def send(self, message):
        self.sock.sendall(encode_message(message))

    def receive(self):
        while b"\n" not in self.buffer:
            data = self.sock.recv(4096)

            if not data:
                raise ConnectionError("Server disconnected.")

            self.buffer += data

        raw, self.buffer = self.buffer.split(b"\n", 1)
        return json.loads(raw.decode("utf-8"))

    def receive_type(self, expected_type):
        while True:
            message = self.receive()

            if message.get("type") == expected_type:
                return message

    def login(self):
        self.send({
            "type": "login",
            "email": EMAIL,
            "password": PASSWORD
        })

        response = self.receive_type("login_response")

        if not response.get("success"):
            raise Exception(f"Login failed: {response}")

        print("[LOGIN] Successfully connected.")

    def close(self):
        self.sock.close()


def run_test(client, test_name, message):

    print(f"\n[TEST] {test_name}")

    client.send(message)

    response = client.receive_type("file_transfer_response")

    if response.get("success") is False:

        print("[PASS] Invalid request rejected.")
        print(f"[SERVER RESPONSE] {response.get('message')}")

        return True

    print("[FAIL] Server accepted an invalid request.")
    print(response)

    return False


def main():

    print("\n========== MIMO INVALID FILE TEST ==========")

    client = TestClient()

    try:

        client.sock.connect((HOST, PORT))
        client.login()

        valid_checksum = "0" * 64

        test_1 = run_test(
            client,
            "Zero-byte file",
            {
                "type": "file_start",
                "receiver_email": "testuser@mimo.com",
                "filename": "empty.pdf",
                "file_size": 0,
                "checksum": valid_checksum
            }
        )

        test_2 = run_test(
            client,
            "Missing filename",
            {
                "type": "file_start",
                "receiver_email": "testuser@mimo.com",
                "file_size": 100,
                "checksum": valid_checksum
            }
        )

        print("\n========== TEST RESULTS ==========")
        print(f"Zero-byte file: {'PASS' if test_1 else 'FAIL'}")
        print(f"Missing filename: {'PASS' if test_2 else 'FAIL'}")

        if test_1 and test_2:
            print("\nINVALID FILE TRANSFER: PASSED")
        else:
            print("\nINVALID FILE TRANSFER: FAILED")

        print("==================================")

    except Exception as error:

        print(f"\n[TEST ERROR] {error}")

    finally:
        client.close()


if __name__ == "__main__":
    main()