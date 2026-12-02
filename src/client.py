import socket
import threading
import base64
import hashlib
from pathlib import Path

from protocol import encode_message, decode_message

HOST = "127.0.0.1"
PORT = 5000

CHUNK_SIZE = 48 * 1024

file_start_lock = threading.Lock()
pending_file_start = None

incoming_files = {}
incoming_files_lock = threading.Lock()




def receive_one_message(client):
    """Receive one complete JSON message."""

    buffer = b""

    while b"\n" not in buffer:

        data = client.recv(1)

        if not data:
            raise ConnectionError("Server disconnected.")

        buffer += data

    raw_message = buffer.split(b"\n", 1)[0]

    return decode_message(raw_message.decode("utf-8"))


def send_request(client, data):
    """Send a request and receive its response."""

    client.sendall(encode_message(data))

    return receive_one_message(client)




def authenticate(client):
    """Handle user registration and login."""

    while True:

        print("\n========== MIMO ==========")
        print("1. Register")
        print("2. Login")
        print("3. Exit")

        choice = input("\nChoose an option: ").strip()

        if choice == "1":

            print("\n--- Create Account ---")

            username = input("Username: ").strip()
            email = input("Email: ").strip()
            password = input("Password: ")
            phone = input("Phone (optional): ").strip()

            request = {
                "type": "register",
                "username": username,
                "email": email,
                "password": password
            }

            if phone:
                request["phone"] = phone

            try:

                response = send_request(client, request)

                print("\n" + response["message"])

            except (OSError, ValueError, KeyError) as error:

                print("Registration error:", error)
                return False

        elif choice == "2":

            print("\n--- Login ---")

            email = input("Email: ").strip()
            password = input("Password: ")

            try:

                response = send_request(client, {
                    "type": "login",
                    "email": email,
                    "password": password
                })

                if response.get("success"):

                    user = response["user"]

                    print("\nWelcome,", user["username"])
                    print("Login successful!")

                    return True

                else:

                    print("\n" + response["message"])

            except (OSError, ValueError, KeyError) as error:

                print("Login error:", error)
                return False

        elif choice == "3":

            return False

        else:

            print("Invalid choice. Please try again.")




def display_message_history(message):
    """Display the user's previous private messages."""

    if not message.get("success"):

        print(
            "\n[ERROR] Could not load message history:",
            message.get("error", "Unknown error")
        )

        return

    messages = message.get("messages", [])

    print("\n========== PRIVATE MESSAGE HISTORY ==========")

    if not messages:

        print("No private messages yet.")

    else:

        for item in messages:

            if item["direction"] == "sent":

                print(
                    f"\n[You -> {item['receiver']}] "
                    f"{item['message']}"
                )

            else:

                print(
                    f"\n[{item['sender']} -> You] "
                    f"{item['message']}"
                )

            print("Time:", item["sent_at"])

    print("\n========== END OF HISTORY ==========\n")




def display_groups(message):
    """Display the groups the user belongs to."""

    if not message.get("success"):

        print(
            "\n[ERROR] Could not load groups:",
            message.get("message", "Unknown error")
        )

        return

    groups = message.get("groups", [])

    print("\n========== MY GROUPS ==========")

    if not groups:

        print("You haven't joined any groups yet.")

    else:

        for group in groups:

            print(
                f"\nID: {group['group_id']}"
                f"\nName: {group['group_name']}"
                f"\nCreated by: {group['created_by']}"
            )

    print("\n===============================\n")


def display_group_history(message):
    """Display messages from a selected group."""

    if not message.get("success"):

        print(
            "\n[ERROR] Could not load group history:",
            message.get("message", "Unknown error")
        )

        return

    messages = message.get("messages", [])

    print("\n========== GROUP MESSAGE HISTORY ==========")

    if not messages:

        print("No messages in this group yet.")

    else:

        for item in messages:

            print(
                f"\n{item['sender']}: {item['message']}"
            )

            print("Time:", item["sent_at"])

    print("\n========== END OF GROUP HISTORY ==========\n")



def handle_incoming_file_start(message):
    """Prepare to receive a new file."""

    transfer_id = message.get("transfer_id")
    filename = message.get("filename")
    file_size = message.get("file_size")
    checksum = message.get("checksum")

    if (
        not isinstance(transfer_id, str)
        or not transfer_id
        or not isinstance(filename, str)
        or not filename.strip()
        or not isinstance(checksum, str)
        or len(checksum) != 64
    ):

        print("\n[FILE ERROR] Invalid file information.")
        return

    if (
        not isinstance(file_size, int)
        or isinstance(file_size, bool)
        or file_size < 0
    ):

        print("\n[FILE ERROR] Invalid file size.")
        return

    try:
        int(checksum, 16)
    except ValueError:
        print("\n[FILE ERROR] Invalid checksum format.")
        return

    downloads_folder = Path("Downloads")
    downloads_folder.mkdir(exist_ok=True)

    safe_filename = Path(filename).name

    if not safe_filename:

        print("\n[FILE ERROR] Invalid filename.")
        return

    temporary_path = downloads_folder / f"{transfer_id}.part"

    try:

        file_object = open(temporary_path, "wb")

    except OSError as error:

        print("\n[FILE ERROR] Could not create file:", error)
        return

    with incoming_files_lock:

        if transfer_id in incoming_files:

            file_object.close()
            temporary_path.unlink(missing_ok=True)

            print("\n[FILE ERROR] Duplicate file transfer.")
            return

        incoming_files[transfer_id] = {
            "filename": safe_filename,
            "file_size": file_size,
            "checksum": checksum.lower(),
            "received_size": 0,
            "hash": hashlib.sha256(),
            "file": file_object,
            "temporary_path": temporary_path
        }

    print(
        f"\n[FILE] Receiving: {safe_filename} "
        f"({file_size} bytes)"
    )


def handle_incoming_file_chunk(message):
    """Decode and write an incoming file chunk."""

    transfer_id = message.get("transfer_id")

    encoded_chunk = message.get("chunk")

    with incoming_files_lock:

        transfer = incoming_files.get(transfer_id)

        if not transfer:

            print("\n[FILE ERROR] Unknown file transfer.")
            return

        if not isinstance(encoded_chunk, str) or not encoded_chunk:

            print("\n[FILE ERROR] Invalid file chunk.")
            return

        try:

            chunk = base64.b64decode(
                encoded_chunk,
                validate=True
            )

            new_size = transfer["received_size"] + len(chunk)

            if new_size > transfer["file_size"]:

                raise ValueError(
                    "Received data exceeds expected file size."
                )

            transfer["file"].write(chunk)
            transfer["hash"].update(chunk)
            transfer["received_size"] = new_size

        except (ValueError, OSError) as error:

            print("\n[FILE ERROR] Could not receive file:", error)

            try:
                transfer["file"].close()
            except OSError:
                pass

            try:
                transfer["temporary_path"].unlink(missing_ok=True)
            except OSError:
                pass

            incoming_files.pop(transfer_id, None)


def get_unique_path(folder, filename):
    """Avoid overwriting an existing downloaded file."""

    destination = folder / filename

    if not destination.exists():
        return destination

    original = Path(filename)

    counter = 1

    while True:

        new_name = (
            f"{original.stem} ({counter}){original.suffix}"
        )

        destination = folder / new_name

        if not destination.exists():
            return destination

        counter += 1


def handle_incoming_file_end(message):
    """Finish receiving and verify the downloaded file."""

    transfer_id = message.get("transfer_id")

    with incoming_files_lock:

        transfer = incoming_files.pop(transfer_id, None)

    if not transfer:

        print("\n[FILE ERROR] File transfer information not found.")
        return

    try:

        transfer["file"].flush()
        transfer["file"].close()

        actual_size = transfer["received_size"]
        expected_size = transfer["file_size"]

        actual_checksum = transfer["hash"].hexdigest()
        expected_checksum = transfer["checksum"]

        if actual_size != expected_size:

            raise ValueError(
                f"File size verification failed. "
                f"Expected: {expected_size}, Received: {actual_size}"
            )

        if actual_checksum != expected_checksum:

            raise ValueError(
                "SHA-256 checksum verification failed."
            )

        downloads_folder = Path("Downloads")

        destination = get_unique_path(
            downloads_folder,
            transfer["filename"]
        )

        transfer["temporary_path"].replace(destination)

        print("\n========== FILE RECEIVED ==========")
        print("Filename:", destination.name)
        print("Size:", actual_size, "bytes")
        print("SHA-256: Verified")
        print("Saved to:", destination.resolve())
        print("===================================\n")

    except (OSError, ValueError) as error:

        print("\n[FILE ERROR]", error)

        try:
            transfer["temporary_path"].unlink(missing_ok=True)
        except OSError:
            pass



def handle_file_transfer_response(message):
    """Handle file transfer start and completion responses."""

    global pending_file_start

    with file_start_lock:

        if pending_file_start is not None:

            if not pending_file_start["event"].is_set():

                pending_file_start["response"] = message

                pending_file_start["event"].set()

                return

    
    if message.get("success"):

        print(
            "\n[FILE]",
            message.get("message", "File transfer completed.")
        )

    else:

        print(
            "\n[FILE ERROR]",
            message.get("message", "File transfer failed.")
        )



def receive_messages(client):
    """Receive messages continuously from the server."""

    buffer = b""

    try:

        while True:

            data = client.recv(1024)

            if not data:
                break

            buffer += data

            while b"\n" in buffer:

                raw_message, buffer = buffer.split(b"\n", 1)

                if not raw_message.strip():
                    continue

                try:

                    message = decode_message(
                        raw_message.decode("utf-8")
                    )

                except (UnicodeDecodeError, ValueError):

                    print("\nInvalid server message")
                    continue

                if not isinstance(message, dict):

                    print("\nInvalid server message format.")
                    continue

                message_type = message.get("type")

                
                if message_type == "chat":

                    print(
                        f"\n{message['sender']}: "
                        f"{message['message']}"
                    )

                
                elif message_type == "system":

                    print(
                        f"\n[SYSTEM] {message['message']}"
                    )

                
                elif message_type == "private_message_history":

                    display_message_history(message)

                
                elif message_type == "private_message":

                    print(
                        f"\n[PRIVATE FROM {message['sender']}] "
                        f"{message['message']}"
                    )

                
                elif message_type == "private_message_response":

                    print(
                        f"\n[PRIVATE] {message['message']}"
                    )

                
                elif message_type == "create_group_response":

                    if message.get("success"):

                        group = message.get("group") or {}

                        print(
                            f"\n[GROUP] "
                            f"{message.get('message', 'Group created successfully!')}"
                        )

                        print(
                            "Group ID:",
                            group.get("group_id", "Not provided")
                        )

                        print(
                            "Group Name:",
                            group.get("group_name", "Not provided")
                        )

                    else:

                        print(
                            "\n[GROUP ERROR]",
                            message.get(
                                "message",
                                "Could not create group."
                            )
                        )

                
                elif message_type == "join_group_response":

                    print(
                        "\n[GROUP]",
                        message.get(
                            "message",
                            "Join request completed."
                        )
                    )

                
                elif message_type == "groups_response":

                    display_groups(message)

                
                elif message_type == "group_history_response":

                    display_group_history(message)

                
                elif message_type == "group_message":

                    print(
                        f"\n[GROUP {message['group_id']}] "
                        f"{message['sender']}: "
                        f"{message['message']}"
                    )

                
                elif message_type == "group_message_response":

                    print(
                        "\n[GROUP]",
                        message.get("message", "Message sent.")
                    )

                
                elif message_type == "file_transfer_response":

                    handle_file_transfer_response(message)

                
                elif message_type == "file_start":

                    handle_incoming_file_start(message)

                
                elif message_type == "file_chunk":

                    handle_incoming_file_chunk(message)

                
                elif message_type == "file_end":

                    handle_incoming_file_end(message)

                
                elif message_type == "error":

                    print(
                        f"\n[ERROR] {message['message']}"
                    )

                print("You: ", end="", flush=True)

    except OSError:

        pass

    finally:

        with incoming_files_lock:

            for transfer_id, transfer in list(incoming_files.items()):

                try:
                    transfer["file"].close()
                except OSError:
                    pass

                try:
                    transfer["temporary_path"].unlink(missing_ok=True)
                except OSError:
                    pass

            incoming_files.clear()

        print("\nDisconnected from server.")


def send_file(client, receiver_email, file_path):
    """Send a file to an online Mimo user."""

    global pending_file_start

    path = Path(file_path).expanduser()

    if not path.exists() or not path.is_file():

        print("[FILE ERROR] File does not exist.")
        return

    filename = path.name
    file_size = path.stat().st_size

    
    if file_size == 0:

        print(
            "[FILE ERROR] Empty files are not supported "
            "by the current server implementation."
        )

        return

    
    checksum_hash = hashlib.sha256()

    try:

        with open(path, "rb") as file:

            while True:

                chunk = file.read(CHUNK_SIZE)

                if not chunk:
                    break

                checksum_hash.update(chunk)

        checksum = checksum_hash.hexdigest()

    except OSError as error:

        print("[FILE ERROR] Could not read file:", error)
        return

    start_event = threading.Event()

    pending = {
        "event": start_event,
        "response": None
    }

    with file_start_lock:

        if pending_file_start is not None:

            print("[FILE ERROR] Another file transfer is starting.")
            return

        pending_file_start = pending

    try:

        
        client.sendall(
            encode_message({
                "type": "file_start",
                "receiver_email": receiver_email,
                "filename": filename,
                "file_size": file_size,
                "checksum": checksum
            })
        )

        
        if not start_event.wait(timeout=15):

            print("[FILE ERROR] Server did not respond.")
            return

        response = pending["response"]

        if not response or not response.get("success"):

            print(
                "\n[FILE ERROR]",
                (response or {}).get(
                    "message",
                    "Could not start file transfer."
                )
            )

            return

        transfer_id = response.get("transfer_id")

        if not transfer_id:

            print("[FILE ERROR] Server did not provide a transfer ID.")
            return

        print(
            f"\n[FILE] Sending {filename} "
            f"({file_size} bytes)..."
        )

        sent_size = 0

        with open(path, "rb") as file:

            while True:

                chunk = file.read(CHUNK_SIZE)

                if not chunk:
                    break

                encoded_chunk = base64.b64encode(
                    chunk
                ).decode("ascii")

                
                client.sendall(
                    encode_message({
                        "type": "file_chunk",
                        "transfer_id": transfer_id,
                        "chunk": encoded_chunk
                    })
                )

                sent_size += len(chunk)

        if sent_size != file_size:

            print("[FILE ERROR] File changed while being sent.")
            return

        
        client.sendall(
            encode_message({
                "type": "file_end",
                "transfer_id": transfer_id
            })
        )

        print(
            "\n[FILE] All chunks sent. "
            "Waiting for server confirmation..."
        )

    except OSError as error:

        print("\n[FILE ERROR] Transfer failed:", error)

    finally:

        with file_start_lock:

            if pending_file_start is pending:
                pending_file_start = None



def handle_command(client, message):
    """Validate and process user commands."""

    parts = message.split(maxsplit=2)

    command = parts[0].lower()

    
    if command == "/pm":

        if len(parts) < 2 or not parts[1].strip():

            print("Usage: /pm email message")
            return

        if len(parts) < 3 or not parts[2].strip():

            print("Private message cannot be empty.")
            return

        client.sendall(
            encode_message({
                "type": "private_message",
                "receiver_email": parts[1],
                "message": parts[2].strip()
            })
        )

        return

    
    if command == "/sendfile":

        if len(parts) < 3:

            print(
                'Usage: /sendfile email "file_path"'
            )

            return

        receiver_email = parts[1].strip()
        file_path = parts[2].strip()

        
        if (
            len(file_path) >= 2
            and file_path[0] == '"'
            and file_path[-1] == '"'
        ):

            file_path = file_path[1:-1]

        send_file(client, receiver_email, file_path)

        return

    
    if command == "/groups":

        if len(parts) != 1:

            print("Usage: /groups")
            return

        client.sendall(
            encode_message({
                "type": "get_groups"
            })
        )

        return

    
    if command == "/create":

        if len(parts) < 2 or not parts[1].strip():

            print("[GROUP ERROR] Group name cannot be empty.")
            return

        group_name = message[len(parts[0]):].strip()

        client.sendall(
            encode_message({
                "type": "create_group",
                "group_name": group_name
            })
        )

        return

    
    if command == "/join":

        if len(parts) != 2:

            print("Usage: /join group_id")
            return

        try:

            group_id = int(parts[1])

            if group_id <= 0:
                raise ValueError

        except ValueError:

            print("Group ID must be a positive number.")
            return

        client.sendall(
            encode_message({
                "type": "join_group",
                "group_id": group_id
            })
        )

        return

    
    if command == "/group":

        if len(parts) < 2:

            print("Usage: /group group_id message")
            return

        try:

            group_id = int(parts[1])

            if group_id <= 0:
                raise ValueError

        except ValueError:

            print("Group ID must be a positive number.")
            return

        if len(parts) < 3 or not parts[2].strip():

            print("Group message cannot be empty.")
            return

        client.sendall(
            encode_message({
                "type": "group_message",
                "group_id": group_id,
                "message": parts[2].strip()
            })
        )

        return

    
    if command == "/history":

        if len(parts) != 2:

            print("Usage: /history group_id")
            return

        try:

            group_id = int(parts[1])

            if group_id <= 0:
                raise ValueError

        except ValueError:

            print("Group ID must be a positive number.")
            return

        client.sendall(
            encode_message({
                "type": "get_group_messages",
                "group_id": group_id
            })
        )

        return

    
    print(
        f"Unknown command: {command}\n"
        "Type a message to chat publicly, or use a valid Mimo command."
    )




def main():

    try:

        with socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM
        ) as client:

            client.connect((HOST, PORT))

            print("Connected to Mimo Server!")

            
            authenticated = authenticate(client)

            if not authenticated:

                print("Leaving Mimo...")
                return

            
            receiver = threading.Thread(
                target=receive_messages,
                args=(client,),
                daemon=True
            )

            receiver.start()

            
            print("\n========== MIMO CHAT ==========")
            print("You can now send messages.")

            print("\nAvailable commands:")
            print("exit                         - Leave Mimo")
            print("/pm email message             - Send a private message")
            print('/sendfile email "file_path"   - Send a file')
            print("/groups                       - Show your groups")
            print("/create group_name            - Create a group")
            print("/join group_id                - Join a group")
            print("/group group_id message       - Send a group message")
            print("/history group_id             - Show group message history")

            print(
                "\nAny other text will be sent as a public message.\n"
            )

            try:

                while True:

                    message = input("You: ").strip()

                    if message.lower() == "exit":
                        break

                    if not message:
                        continue

                    # COMMANDS
                    if message.startswith("/"):

                        handle_command(client, message)
                        continue

                    # PUBLIC CHAT
                    client.sendall(
                        encode_message({
                            "type": "chat",
                            "message": message
                        })
                    )

            except (OSError, EOFError, KeyboardInterrupt):

                pass

            finally:

                try:
                    client.shutdown(socket.SHUT_RDWR)

                except OSError:
                    pass

    except ConnectionRefusedError:

        print("Cannot connect to Mimo Server. Is the server running?")

    except OSError as error:

        print("Connection error:", error)


if __name__ == "__main__":
    main()