import socket
import threading
import hashlib
import base64
import json
import time
from pathlib import Path

from protocol import encode_message, decode_message




HOST = "127.0.0.1"
PORT = 5000

CHUNK_SIZE = 48 * 1024

DOWNLOAD_DIR = Path(__file__).resolve().parent / "Concurrent_Downloads"

USERS = [
    {
        "email": "menna@test.com",
        "password": "Mimo12345",
        "file": Path(r"C:\Users\WEST\Downloads\CH01_VID03_Developing vs. Testing.pdf")
    },
    {
        "email": "testuser@mimo.com",
        "password": "Mimo12345",
        "file": Path(r"C:\Users\WEST\Downloads\CH02_VID02_Why it’s called bug.pdf")
    }
]


# ==========================================
# TEST CLIENT
# ==========================================

class TestClient:

    def __init__(self, email, password, file_path):

        self.email = email
        self.password = password
        self.file_path = file_path

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.settimeout(15)

        self.send_lock = threading.Lock()
        self.start_event = threading.Event()
        self.finish_event = threading.Event()

        self.start_response = None
        self.finish_response = None

        self.incoming_files = {}

        self.running = True
        self.login_success = False

        self.received_success = threading.Event()
        self.received_results = []

    # ======================================
    # SEND
    # ======================================

    def send(self, message):

        with self.send_lock:
            self.sock.sendall(encode_message(message))

    # ======================================
    # RECEIVE ONE MESSAGE
    # ======================================

    def receive_one(self):

        buffer = b""

        while b"\n" not in buffer:

            data = self.sock.recv(4096)

            if not data:
                raise ConnectionError("Server disconnected.")

            buffer += data

        raw, remaining = buffer.split(b"\n", 1)

        # Preserve any extra bytes received.
        self.initial_buffer = remaining

        return decode_message(raw.decode("utf-8"))

    # ======================================
    # LOGIN
    # ======================================

    def login(self):

        self.sock.connect((HOST, PORT))

        self.send({
            "type": "login",
            "email": self.email,
            "password": self.password
        })

        response = self.receive_one()

        if response.get("type") != "login_response":
            raise RuntimeError(f"Unexpected login response: {response}")

        if not response.get("success"):
            raise RuntimeError(
                f"Login failed for {self.email}: "
                f"{response.get('message')}"
            )

        self.login_success = True

        print(f"[LOGIN] {self.email} connected successfully.")

        # Consume private history response.
        history = self.receive_one()

        if history.get("type") != "private_message_history":
            raise RuntimeError(
                f"Unexpected history response: {history}"
            )

        self.initial_buffer = b""

    # ======================================
    # FILE START
    # ======================================

    def handle_file_start(self, message):

        transfer_id = message.get("transfer_id")
        filename = message.get("filename")
        file_size = message.get("file_size")
        checksum = message.get("checksum")

        if (
            not isinstance(transfer_id, str)
            or not isinstance(filename, str)
            or not isinstance(file_size, int)
            or isinstance(file_size, bool)
            or file_size <= 0
            or not isinstance(checksum, str)
        ):
            print("[ERROR] Invalid incoming file metadata.")
            return

        DOWNLOAD_DIR.mkdir(exist_ok=True)

        safe_name = Path(filename).name
        destination = DOWNLOAD_DIR / safe_name

        counter = 1

        while destination.exists():

            destination = DOWNLOAD_DIR / (
                f"{Path(safe_name).stem} ({counter})"
                f"{Path(safe_name).suffix}"
            )

            counter += 1

        temp_path = destination.with_name(
            destination.name + ".part"
        )

        self.incoming_files[transfer_id] = {
            "filename": filename,
            "file_size": file_size,
            "checksum": checksum,
            "destination": destination,
            "temp_path": temp_path,
            "file": open(temp_path, "wb"),
            "received": 0,
            "hash": hashlib.sha256()
        }

        print(
            f"\n[RECEIVING] {self.email} <- {filename} "
            f"({file_size:,} bytes)"
        )

    # ======================================
    # FILE CHUNK
    # ======================================

    def handle_file_chunk(self, message):

        transfer_id = message.get("transfer_id")
        chunk = message.get("chunk")

        transfer = self.incoming_files.get(transfer_id)

        if transfer is None or not isinstance(chunk, str):
            print("[ERROR] Invalid incoming chunk.")
            return

        try:

            decoded = base64.b64decode(
                chunk,
                validate=True
            )

            transfer["received"] += len(decoded)

            if transfer["received"] > transfer["file_size"]:
                raise ValueError("Received data exceeds expected size.")

            transfer["file"].write(decoded)
            transfer["hash"].update(decoded)

        except Exception as error:

            print(f"[ERROR] Chunk processing failed: {error}")

            transfer["file"].close()
            transfer["temp_path"].unlink(missing_ok=True)

            del self.incoming_files[transfer_id]

    # ======================================
    # FILE END
    # ======================================

    def handle_file_end(self, message):

        transfer_id = message.get("transfer_id")

        transfer = self.incoming_files.pop(
            transfer_id,
            None
        )

        if transfer is None:
            print("[ERROR] Unknown incoming transfer.")
            return

        transfer["file"].close()

        actual_size = transfer["received"]
        actual_hash = transfer["hash"].hexdigest()

        size_ok = actual_size == transfer["file_size"]
        hash_ok = actual_hash == transfer["checksum"]

        if size_ok and hash_ok:

            transfer["temp_path"].replace(
                transfer["destination"]
            )

            print("\n========== FILE VERIFIED ==========")
            print("Receiver:", self.email)
            print("Filename:", transfer["filename"])
            print("Size:", actual_size, "bytes")
            print("SHA-256: Verified")
            print("Saved to:", transfer["destination"])
            print("===================================\n")

            self.received_results.append(True)

        else:

            transfer["temp_path"].unlink(missing_ok=True)

            print("\n[FILE VERIFICATION FAILED]")
            print("Size correct:", size_ok)
            print("SHA-256 correct:", hash_ok)

            self.received_results.append(False)

        self.received_success.set()

    # ======================================
    # HANDLE SERVER RESPONSES
    # ======================================

    def handle_response(self, message):

        if not self.start_event.is_set():

            self.start_response = message
            self.start_event.set()

        else:

            self.finish_response = message
            self.finish_event.set()

    # ======================================
    # RECEIVE LOOP
    # ======================================

    def receive_loop(self):

        buffer = getattr(self, "initial_buffer", b"")

        while self.running:

            try:

                data = self.sock.recv(65536)

                if not data:
                    break

                buffer += data

                while b"\n" in buffer:

                    raw, buffer = buffer.split(b"\n", 1)

                    if not raw.strip():
                        continue

                    message = decode_message(
                        raw.decode("utf-8")
                    )

                    message_type = message.get("type")

                    if message_type == "file_start":

                        self.handle_file_start(message)

                    elif message_type == "file_chunk":

                        self.handle_file_chunk(message)

                    elif message_type == "file_end":

                        self.handle_file_end(message)

                    elif message_type == "file_transfer_response":

                        self.handle_response(message)

                    elif message_type == "system":

                        print(
                            f"[SYSTEM] {message.get('message')}"
                        )

                    elif message_type == "error":

                        print(
                            f"[SERVER ERROR] {message.get('message')}"
                        )

            except socket.timeout:
                continue

            except Exception as error:

                if self.running:
                    print(
                        f"[RECEIVE ERROR] {self.email}: {error}"
                    )

                break

    # ======================================
    # SEND FILE
    # ======================================

    def send_file(self, receiver_email):

        if not self.file_path.is_file():

            print(
                f"[ERROR] File not found: {self.file_path}"
            )

            return False

        file_size = self.file_path.stat().st_size

        if file_size <= 0:
            print("[ERROR] Empty files are not supported.")
            return False

        hasher = hashlib.sha256()

        with open(self.file_path, "rb") as file:

            while True:

                data = file.read(CHUNK_SIZE)

                if not data:
                    break

                hasher.update(data)

        checksum = hasher.hexdigest()

        self.start_event.clear()
        self.finish_event.clear()

        self.start_response = None
        self.finish_response = None

        print(
            f"\n[SENDING] {self.email} -> {receiver_email}"
        )

        self.send({
            "type": "file_start",
            "receiver_email": receiver_email,
            "filename": self.file_path.name,
            "file_size": file_size,
            "checksum": checksum
        })

        if not self.start_event.wait(timeout=30):

            print("[ERROR] File start response timed out.")
            return False

        if not self.start_response.get("success"):

            print(
                "[ERROR] ",
                self.start_response.get("message")
            )

            return False

        transfer_id = self.start_response.get("transfer_id")

        try:

            with open(self.file_path, "rb") as file:

                while True:

                    chunk = file.read(CHUNK_SIZE)

                    if not chunk:
                        break

                    encoded = base64.b64encode(
                        chunk
                    ).decode("ascii")

                    self.send({
                        "type": "file_chunk",
                        "transfer_id": transfer_id,
                        "chunk": encoded
                    })

            self.send({
                "type": "file_end",
                "transfer_id": transfer_id
            })

            print(
                f"[SENDING] All chunks sent: {self.file_path.name}"
            )

            if not self.finish_event.wait(timeout=60):

                print("[ERROR] Final confirmation timed out.")
                return False

            if self.finish_response.get("success"):

                print(
                    f"[SUCCESS] {self.file_path.name} sent successfully."
                )

                return True

            print(
                "[ERROR] ",
                self.finish_response.get("message")
            )

            return False

        except Exception as error:

            print(f"[SEND ERROR] {error}")
            return False

    # ======================================
    # CLOSE
    # ======================================

    def close(self):

        self.running = False

        for transfer in self.incoming_files.values():

            try:
                transfer["file"].close()
                transfer["temp_path"].unlink(missing_ok=True)
            except OSError:
                pass

        self.incoming_files.clear()

        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

        self.sock.close()


# ==========================================
# MAIN TEST
# ==========================================

def main():

    print("\n========== MIMO CONCURRENT FILE TEST ==========\n")

    for user in USERS:

        if not user["file"].is_file():

            print(
                f"[ERROR] File does not exist:\n{user['file']}"
            )

            print("\nUpdate the file paths in USERS first.")
            return

    clients = []

    try:

        # Create and login both clients.
        for user in USERS:

            client = TestClient(
                user["email"],
                user["password"],
                user["file"]
            )

            client.login()
            clients.append(client)

        # Start receiving threads.
        for client in clients:

            threading.Thread(
                target=client.receive_loop,
                daemon=True
            ).start()

        print("\n[READY] Both users are online.")
        print("[TEST] Starting simultaneous transfers...\n")

        time.sleep(1)

        barrier = threading.Barrier(2)

        results = {}

        def transfer(client, receiver_email):

            try:

                barrier.wait()

                results[client.email] = client.send_file(
                    receiver_email
                )

            except Exception as error:

                print(
                    f"[TEST ERROR] {client.email}: {error}"
                )

                results[client.email] = False

        threads = [

            threading.Thread(
                target=transfer,
                args=(clients[0], clients[1].email)
            ),

            threading.Thread(
                target=transfer,
                args=(clients[1], clients[0].email)
            )
        ]

        for thread in threads:
            thread.start()

        for thread in threads:
            thread.join()

        # Give receivers time to finish verification.
        time.sleep(2)

        print("\n========== TEST RESULTS ==========")

        for client in clients:

            sent = results.get(client.email, False)

            received = (
                client.received_results[-1]
                if client.received_results
                else False
            )

            print(f"\nUser: {client.email}")
            print("Sending:", "PASS" if sent else "FAIL")
            print("Receiving:", "PASS" if received else "FAIL")

        all_passed = (
            all(results.values())
            and all(
                client.received_results
                for client in clients
            )
            and all(
                client.received_results[-1]
                for client in clients
            )
        )

        print("\n===================================")

        if all_passed:
            print("CONCURRENT FILE TRANSFER: PASSED")
        else:
            print("CONCURRENT FILE TRANSFER: FAILED")

        print("===================================\n")

    except Exception as error:

        print(f"\n[TEST FAILED] {error}")

    finally:

        for client in clients:
            client.close()


if __name__ == "__main__":
    main()