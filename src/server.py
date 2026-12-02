import socket
import threading
import uuid

from protocol import encode_message, decode_message

from database import (
    register_user,
    login_user,
    save_private_message,
    get_private_messages,
    create_group,
    join_group,
    get_user_groups,
    save_group_message,
    get_group_messages
)

HOST = "0.0.0.0"
PORT = 5000


clients = {}
clients_lock = threading.Lock()
broadcast_lock = threading.Lock()


file_transfers = {}
file_transfers_lock = threading.Lock()




def send_message(client, message):
    """Send one JSON message to a client."""

    client.sendall(encode_message(message))




def broadcast(message):
    """Send a message to all authenticated clients."""

    with clients_lock:
        connected_clients = list(clients.keys())

    failed_clients = []

    with broadcast_lock:

        for client in connected_clients:

            try:
                send_message(client, message)

            except OSError:
                failed_clients.append(client)

    for client in failed_clients:

        with clients_lock:
            clients.pop(client, None)

        try:
            client.close()
        except OSError:
            pass




def broadcast_to_group(group_id, message):
    """Send a message only to online members of a group."""

    with clients_lock:
        connected_clients = list(clients.items())

    group_clients = []

    for client, user in connected_clients:

        success, groups = get_user_groups(user["user_id"])

        if not success:
            continue

        if any(
            group["group_id"] == group_id
            for group in groups
        ):
            group_clients.append(client)

    failed_clients = []

    for client in group_clients:

        try:
            send_message(client, message)

        except OSError:
            failed_clients.append(client)

    for client in failed_clients:

        with clients_lock:
            clients.pop(client, None)

        try:
            client.close()
        except OSError:
            pass




def handle_file_start(conn, message, sender):
    """Start a new file transfer."""

    receiver_email = message.get("receiver_email")
    filename = message.get("filename")
    file_size = message.get("file_size")
    checksum = message.get("checksum")

    if (
        not isinstance(receiver_email, str)
        or not receiver_email.strip()
        or not isinstance(filename, str)
        or not filename.strip()
        or not isinstance(file_size, int)
        or isinstance(file_size, bool)
        or file_size <= 0
        or not isinstance(checksum, str)
        or len(checksum) != 64
    ):

        send_message(conn, {
            "type": "file_transfer_response",
            "success": False,
            "message": "Invalid file transfer information."
        })

        return


    with clients_lock:

        receiver_conn = next(
            (
                client
                for client, user in clients.items()
                if user["email"].lower() == receiver_email.strip().lower()
            ),
            None
        )

    if receiver_conn is None:

        send_message(conn, {
            "type": "file_transfer_response",
            "success": False,
            "message": "Recipient does not exist or is offline."
        })

        return

    if receiver_conn == conn:

        send_message(conn, {
            "type": "file_transfer_response",
            "success": False,
            "message": "You cannot send a file to yourself."
        })

        return

    transfer_id = str(uuid.uuid4())

    with file_transfers_lock:

        file_transfers[transfer_id] = {
            "sender": conn,
            "receiver": receiver_conn,
            "filename": filename,
            "file_size": file_size,
            "checksum": checksum
        }

    try:

        send_message(receiver_conn, {
            "type": "file_start",
            "transfer_id": transfer_id,
            "sender": sender["username"],
            "filename": filename,
            "file_size": file_size,
            "checksum": checksum
        })

        send_message(conn, {
            "type": "file_transfer_response",
            "success": True,
            "message": "File transfer started.",
            "transfer_id": transfer_id
        })

        print(
            f"[FILE START] {sender['username']} -> "
            f"{receiver_email}: {filename} ({file_size} bytes)"
        )

    except OSError:

        with file_transfers_lock:
            file_transfers.pop(transfer_id, None)

        send_message(conn, {
            "type": "file_transfer_response",
            "success": False,
            "message": "Could not contact the recipient."
        })


def handle_file_chunk(conn, message):
    """Forward a file chunk to the intended receiver."""

    transfer_id = message.get("transfer_id")
    chunk = message.get("chunk")

    if (
        not isinstance(transfer_id, str)
        or not isinstance(chunk, str)
        or not chunk
        or len(chunk) > 100000
    ):

        send_message(conn, {
            "type": "file_transfer_response",
            "success": False,
            "message": "Invalid file chunk."
        })

        return

    with file_transfers_lock:

        transfer = file_transfers.get(transfer_id)

    if transfer is None or transfer["sender"] != conn:

        send_message(conn, {
            "type": "file_transfer_response",
            "success": False,
            "message": "Invalid or unauthorized file transfer."
        })

        return

    try:

        send_message(transfer["receiver"], {
            "type": "file_chunk",
            "transfer_id": transfer_id,
            "chunk": chunk
        })

    except OSError:

        with file_transfers_lock:
            file_transfers.pop(transfer_id, None)

        send_message(conn, {
            "type": "file_transfer_response",
            "success": False,
            "message": "Recipient disconnected during file transfer."
        })


def handle_file_end(conn, message):
    """Notify the receiver that the file transfer has finished."""

    transfer_id = message.get("transfer_id")

    if not isinstance(transfer_id, str):

        return

    with file_transfers_lock:

        transfer = file_transfers.get(transfer_id)

        if transfer is None or transfer["sender"] != conn:
            return

        file_transfers.pop(transfer_id, None)

    try:

        send_message(transfer["receiver"], {
            "type": "file_end",
            "transfer_id": transfer_id
        })

        send_message(conn, {
            "type": "file_transfer_response",
            "success": True,
            "message": "File sent successfully."
        })

        print(
            f"[FILE END] {transfer['filename']} transfer completed."
        )

    except OSError:

        send_message(conn, {
            "type": "file_transfer_response",
            "success": False,
            "message": "File transfer could not be completed."
        })




def handle_client(conn, addr):

    print(f"[CONNECTED] {addr}")

    buffer = b""
    authenticated = False

    try:

        while True:

            data = conn.recv(1024)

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

                    send_message(conn, {
                        "type": "error",
                        "message": "Invalid JSON message"
                    })

                    continue

                if not isinstance(message, dict):

                    send_message(conn, {
                        "type": "error",
                        "message": "Message must be a JSON object"
                    })

                    continue

                message_type = message.get("type")

                

                if message_type == "register":

                    if authenticated:

                        send_message(conn, {
                            "type": "error",
                            "message": "You are already logged in."
                        })

                        continue

                    username = message.get("username")
                    email = message.get("email")
                    password = message.get("password")
                    phone = message.get("phone")

                    if not all(
                        isinstance(value, str) and value.strip()
                        for value in (username, email, password)
                    ):

                        send_message(conn, {
                            "type": "register_response",
                            "success": False,
                            "message": "Invalid registration data."
                        })

                        continue

                    if phone is not None and not isinstance(phone, str):

                        send_message(conn, {
                            "type": "register_response",
                            "success": False,
                            "message": "Invalid phone number."
                        })

                        continue

                    success, result = register_user(
                        username.strip(),
                        email.strip(),
                        password,
                        phone.strip() if phone else None
                    )

                    send_message(conn, {
                        "type": "register_response",
                        "success": success,
                        "message": result
                    })

                

                elif message_type == "login":

                    if authenticated:

                        send_message(conn, {
                            "type": "error",
                            "message": "You are already logged in."
                        })

                        continue

                    email = message.get("email")
                    password = message.get("password")

                    if (
                        not isinstance(email, str)
                        or not isinstance(password, str)
                    ):

                        send_message(conn, {
                            "type": "login_response",
                            "success": False,
                            "message": "Invalid login data."
                        })

                        continue

                    success, result = login_user(
                        email.strip(),
                        password
                    )

                    if success:

                        with clients_lock:
                            clients[conn] = result

                        authenticated = True

                        send_message(conn, {
                            "type": "login_response",
                            "success": True,
                            "message": "Login successful!",
                            "user": result
                        })

                        history_success, history = get_private_messages(
                            result["user_id"]
                        )

                        send_message(conn, {
                            "type": "private_message_history",
                            "success": history_success,
                            "messages": history if history_success else [],
                            "error": None if history_success else history
                        })

                        print(
                            f"[LOGIN] {result['username']} connected from {addr}"
                        )

                        broadcast({
                            "type": "system",
                            "message": f"{result['username']} joined the chat"
                        })

                    else:

                        send_message(conn, {
                            "type": "login_response",
                            "success": False,
                            "message": result
                        })

                

                elif message_type == "chat":

                    if not authenticated:

                        send_message(conn, {
                            "type": "error",
                            "message": "Please login first."
                        })

                        continue

                    content = message.get("message")

                    if not isinstance(content, str) or not content.strip():

                        send_message(conn, {
                            "type": "error",
                            "message": "Chat message cannot be empty."
                        })

                        continue

                    with clients_lock:
                        user = clients.get(conn)

                    if user is None:
                        continue

                    print(
                        f"[MESSAGE] {user['username']}: {content}"
                    )

                    broadcast({
                        "type": "chat",
                        "sender": user["username"],
                        "message": content
                    })

                

                elif message_type == "private_message":

                    if not authenticated:

                        send_message(conn, {
                            "type": "error",
                            "message": "Please login first."
                        })

                        continue

                    receiver_email = message.get("receiver_email")
                    content = message.get("message")

                    if (
                        not isinstance(receiver_email, str)
                        or not isinstance(content, str)
                    ):

                        send_message(conn, {
                            "type": "private_message_response",
                            "success": False,
                            "message": "Invalid private message data."
                        })

                        continue

                    if not receiver_email.strip() or not content.strip():

                        send_message(conn, {
                            "type": "private_message_response",
                            "success": False,
                            "message": "Recipient and message cannot be empty."
                        })

                        continue

                    with clients_lock:
                        sender = clients.get(conn)

                    if sender is None:
                        continue

                    success, result = save_private_message(
                        sender["user_id"],
                        receiver_email.strip(),
                        content
                    )

                    if not success:

                        send_message(conn, {
                            "type": "private_message_response",
                            "success": False,
                            "message": result
                        })

                        continue

                    receiver_id = result["receiver_id"]

                    with clients_lock:

                        receiver_conn = next(
                            (
                                client
                                for client, user in clients.items()
                                if user["user_id"] == receiver_id
                            ),
                            None
                        )

                    if receiver_conn is None:

                        send_message(conn, {
                            "type": "private_message_response",
                            "success": True,
                            "message": "Message saved. Recipient is offline.",
                            "delivered": False
                        })

                        continue

                    try:

                        send_message(receiver_conn, {
                            "type": "private_message",
                            "sender": sender["username"],
                            "message": content
                        })

                        send_message(conn, {
                            "type": "private_message_response",
                            "success": True,
                            "message": (
                                f"Private message sent to {result['username']}."
                            ),
                            "delivered": True
                        })

                        print(
                            f"[PRIVATE MESSAGE] "
                            f"{sender['username']} -> "
                            f"{result['username']}: {content}"
                        )

                    except OSError:

                        send_message(conn, {
                            "type": "private_message_response",
                            "success": True,
                            "message": "Message saved, but delivery failed.",
                            "delivered": False
                        })

                

                elif message_type == "create_group":

                    if not authenticated:

                        send_message(conn, {
                            "type": "error",
                            "message": "Please login first."
                        })

                        continue

                    group_name = message.get("group_name")

                    if not isinstance(group_name, str):

                        send_message(conn, {
                            "type": "create_group_response",
                            "success": False,
                            "message": "Invalid group name."
                        })

                        continue

                    with clients_lock:
                        user = clients.get(conn)

                    if user is None:
                        continue

                    success, result = create_group(
                        user["user_id"],
                        group_name
                    )

                    if success:

                        print(
                            f"[GROUP CREATED] "
                            f"{user['username']} created "
                            f"{result['group_name']}"
                        )

                        send_message(conn, {
                            "type": "create_group_response",
                            "success": True,
                            "message": "Group created successfully!",
                            "group": result
                        })

                    else:

                        send_message(conn, {
                            "type": "create_group_response",
                            "success": False,
                            "message": result
                        })


                elif message_type == "join_group":

                    if not authenticated:

                        send_message(conn, {
                            "type": "error",
                            "message": "Please login first."
                        })

                        continue

                    group_id = message.get("group_id")

                    if (
                        isinstance(group_id, bool)
                        or not isinstance(group_id, int)
                    ):

                        send_message(conn, {
                            "type": "join_group_response",
                            "success": False,
                            "message": "Invalid group ID."
                        })

                        continue

                    with clients_lock:
                        user = clients.get(conn)

                    if user is None:
                        continue

                    success, result = join_group(
                        user["user_id"],
                        group_id
                    )

                    send_message(conn, {
                        "type": "join_group_response",
                        "success": success,
                        "message": result
                    })

                    if success:

                        print(
                            f"[GROUP JOIN] "
                            f"{user['username']} joined group {group_id}"
                        )

                

                elif message_type == "get_groups":

                    if not authenticated:

                        send_message(conn, {
                            "type": "error",
                            "message": "Please login first."
                        })

                        continue

                    with clients_lock:
                        user = clients.get(conn)

                    if user is None:
                        continue

                    success, result = get_user_groups(
                        user["user_id"]
                    )

                    send_message(conn, {
                        "type": "groups_response",
                        "success": success,
                        "groups": result if success else [],
                        "message": None if success else result
                    })

                
                elif message_type == "group_message":

                    if not authenticated:

                        send_message(conn, {
                            "type": "error",
                            "message": "Please login first."
                        })

                        continue

                    group_id = message.get("group_id")
                    content = message.get("message")

                    if (
                        isinstance(group_id, bool)
                        or not isinstance(group_id, int)
                        or not isinstance(content, str)
                        or not content.strip()
                    ):

                        send_message(conn, {
                            "type": "group_message_response",
                            "success": False,
                            "message": "Invalid group message data."
                        })

                        continue

                    with clients_lock:
                        sender = clients.get(conn)

                    if sender is None:
                        continue

                    success, result = save_group_message(
                        sender["user_id"],
                        group_id,
                        content
                    )

                    if not success:

                        send_message(conn, {
                            "type": "group_message_response",
                            "success": False,
                            "message": result
                        })

                        continue

                    group_message = {
                        "type": "group_message",
                        "group_id": group_id,
                        "sender": sender["username"],
                        "message": content.strip()
                    }

                    broadcast_to_group(
                        group_id,
                        group_message
                    )

                    print(
                        f"[GROUP MESSAGE] "
                        f"{sender['username']} "
                        f"(Group {group_id}): {content}"
                    )

                    send_message(conn, {
                        "type": "group_message_response",
                        "success": True,
                        "message": "Group message sent successfully."
                    })

                
                

                elif message_type == "get_group_messages":

                    if not authenticated:

                        send_message(conn, {
                            "type": "error",
                            "message": "Please login first."
                        })

                        continue

                    group_id = message.get("group_id")

                    if (
                        isinstance(group_id, bool)
                        or not isinstance(group_id, int)
                    ):

                        send_message(conn, {
                            "type": "group_history_response",
                            "success": False,
                            "messages": [],
                            "message": "Invalid group ID."
                        })

                        continue

                    with clients_lock:
                        user = clients.get(conn)

                    if user is None:
                        continue

                    success, result = get_group_messages(
                        user["user_id"],
                        group_id
                    )

                    send_message(conn, {
                        "type": "group_history_response",
                        "success": success,
                        "group_id": group_id,
                        "messages": result if success else [],
                        "message": None if success else result
                    })

            

                elif message_type == "file_start":

                    if not authenticated:

                        send_message(conn, {
                            "type": "error",
                            "message": "Please login first."
                        })

                        continue

                    with clients_lock:
                        sender = clients.get(conn)

                    if sender is None:
                        continue

                    handle_file_start(conn, message, sender)


                elif message_type == "file_chunk":

                    if not authenticated:

                        send_message(conn, {
                            "type": "error",
                            "message": "Please login first."
                        })

                        continue

                    handle_file_chunk(conn, message)

            

                elif message_type == "file_end":

                    if not authenticated:

                        send_message(conn, {
                            "type": "error",
                            "message": "Please login first."
                        })

                        continue

                    handle_file_end(conn, message)

                

                else:

                    send_message(conn, {
                        "type": "error",
                        "message": f"Unknown message type: {message_type}"
                    })

    except OSError as error:

        print(f"[ERROR] {addr}: {error}")

    finally:

        
        with file_transfers_lock:

            abandoned_transfers = [
                transfer_id
                for transfer_id, transfer in file_transfers.items()
                if (
                    transfer["sender"] == conn
                    or transfer["receiver"] == conn
                )
            ]

            for transfer_id in abandoned_transfers:
                file_transfers.pop(transfer_id, None)

        with clients_lock:
            user = clients.pop(conn, None)

        conn.close()

        print(f"[DISCONNECTED] {addr}")

        if user:

            broadcast({
                "type": "system",
                "message": f"{user['username']} left the chat"
            })




def main():

    with socket.socket(
        socket.AF_INET,
        socket.SOCK_STREAM
    ) as server:

        server.setsockopt(
            socket.SOL_SOCKET,
            socket.SO_REUSEADDR,
            1
        )

        server.bind((HOST, PORT))
        server.listen()

        print(f"[STARTED] Server listening on port {PORT}")

        while True:

            conn, addr = server.accept()

            thread = threading.Thread(
                target=handle_client,
                args=(conn, addr),
                daemon=True
            )

            thread.start()


if __name__ == "__main__":
    main()