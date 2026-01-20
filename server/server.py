# server.py
import socket
import threading
import sys
import time
import firebase_admin
from firebase_admin import credentials, firestore
from firebase_admin import db

# --- Server Configuration ---
HOST = '0.0.0.0'  # Accept connections from any available network interface
CHAT_PORT = 7070  # TCP port for chat connections (MUST MATCH ANDROID CLIENT'S CHAT_SERVER_PORT)
DB_COLLECTION_PATH = "artifacts"
DB_APP_ID = "collegechatapp"  # The same ID the Android app will use
DB_SERVER_DOC_ID = "server_info"  # The document ID for the server's IP

# --- Global Server State ---
server_socket_tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
server_socket_tcp.bind((HOST, CHAT_PORT))
server_socket_tcp.listen()

client_nicknames = {}  # Maps client sockets to their nicknames
client_lock = threading.Lock()  # Protects access to client_nicknames

# --- Initialize Firebase Admin SDK (Professional / Cleaner) ---
def init_firebase():
    """Initializes the Firebase Admin SDK and returns a Firestore client."""
    try:
        cred = credentials.Certificate("key.json")
        app = firebase_admin.initialize_app(cred)
        db_client = firestore.client(app)
        print(f"✅ Firebase initialized for project: {app.project_id}")
        return db_client
    except Exception as e:
        print(f"❌ Failed to initialize Firebase: {e}")
        sys.exit(1)

db = init_firebase()

# --- Helper Function to Get Local IP Address ---
def get_local_ip():
    """
    Attempts to get the local IP address of the machine.
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('8.8.8.8', 1))
        IP = s.getsockname()[0]
    except Exception:
        IP = '127.0.0.1'
    finally:
        s.close()
    return IP

# --- Firestore IP Update Helper ---
def update_server_ip(ip_value: str):
    """
    Uploads the server's IP and timestamp to Firestore.
    Path: artifacts/collegechatapp/public/data/server_info_collection/server_info
    """
    try:
        doc_ref = (
            db.collection("artifacts")
            .document("collegechatapp")
            .collection("public")
            .document("data")
            .collection("server_info_collection")
            .document("server_info")
        )
        doc_ref.set({
            "serverIp": ip_value,
            "timestamp": firestore.SERVER_TIMESTAMP
        })
        print(f"✅ IP {ip_value} written to Firestore at app path.")
    except Exception as e:
        print(f"❌ Failed to write IP: {e}")

# --- Firestore IP Registration Loop ---
def register_ip_to_firestore():
    """
    Periodically checks the local IP and updates the Firestore database if it changes.
    """
    last_ip = None
    while True:
        try:
            current_ip = get_local_ip()
            print(f"[DEBUG] current_ip = {current_ip}, last_ip = {last_ip}")
            if current_ip != last_ip:
                print(f"[DEBUG] IP changed, calling update_server_ip()")
                update_server_ip(current_ip)
                last_ip = current_ip
        except Exception as e:
            print(f"❌ Error during IP registration loop: {e}")
        sys.stdout.flush()
        time.sleep(10)


# --- Chat Handling Functions (same as before) ---
def broadcast(message, sender_socket=None):
    """
    Sends a message to all connected clients.
    Adds a newline character so BufferedReader.readLine() on client works.
    """
    if isinstance(message, str):
        message = message.encode('utf-8')

    with client_lock:
        # Create a list to safely iterate over and remove clients
        clients_to_remove = []
        for client_socket_iter in list(client_nicknames.keys()):
            try:
                client_socket_iter.send(message + b'\n')
            except Exception as e:
                print(f"Error broadcasting to {client_nicknames.get(client_socket_iter, 'Unknown')}: {e}")
                clients_to_remove.append(client_socket_iter)

        for client_socket_iter in clients_to_remove:
            remove_client(client_socket_iter)

def remove_client(client_socket):
    """
    Removes a disconnected client and notifies others.
    """
    with client_lock:
        if client_socket in client_nicknames:
            nickname = client_nicknames.pop(client_socket)
            try:
                client_socket.close()
            except Exception as e:
                print(f"Error closing socket for {nickname}: {e}")
            print(f"{nickname} disconnected.")
            sys.stdout.flush()
            broadcast(f"{nickname} left the chat!")

def handle_client(client_socket, client_address):
    """
    Handles nickname registration and incoming chat messages.
    """
    current_nickname = "Unknown"
    try:
        client_socket.send("NICK\n".encode('utf-8'))
        print(f"[{client_address}] Sent NICK prompt.")
        sys.stdout.flush()

        # Use a file-like object to read lines
        reader = client_socket.makefile('r')
        received_nickname = reader.readline().strip()

        if not received_nickname:
            client_socket.send("Error: Nickname cannot be empty.\n".encode('utf-8'))
            print(f"[{client_address}] Empty nickname received. Disconnecting.")
            sys.stdout.flush()
            remove_client(client_socket)
            return

        with client_lock:
            if received_nickname in client_nicknames.values():
                client_socket.send("Error: Nickname already taken. Please choose another.\n".encode('utf-8'))
                print(f"[{client_address}] Nickname '{received_nickname}' already taken. Disconnecting.")
                sys.stdout.flush()
                remove_client(client_socket)
                return
            client_nicknames[client_socket] = received_nickname
            current_nickname = received_nickname

        print(f"[{client_address}] Registered as: {current_nickname}")
        sys.stdout.flush()

        broadcast(f"{current_nickname} joined the chat!")
        client_socket.send("Connected to the chat!\n".encode('utf-8'))
        sys.stdout.flush()

        while True:
            # Read messages line by line
            message = reader.readline()
            if not message:
                break
            
            message = message.strip()
            if message:
                print(f"[{current_nickname}] received: {message}")
                sys.stdout.flush()
                broadcast(message)

    except ConnectionResetError:
        print(f"[{client_address}] Connection reset.")
        sys.stdout.flush()
    except UnicodeDecodeError:
        print(f"[{client_address}] Sent non-UTF-8 data. Disconnecting.")
        sys.stdout.flush()
    except Exception as e:
        print(f"[{client_address}] Error handling client: {e}")
        sys.stdout.flush()
    finally:
        remove_client(client_socket)

def receive_connections():
    """
    Listens for incoming client connections (TCP) and starts a new thread for each.
    """
    print(f"Server is listening for chat connections on {HOST}:{CHAT_PORT}")
    sys.stdout.flush()
    while True:
        try:
            client_socket, client_address = server_socket_tcp.accept()
            print(f"Incoming chat connection from {client_address}")
            sys.stdout.flush()
            thread = threading.Thread(target=handle_client, args=(client_socket, client_address))
            thread.daemon = True
            thread.start()
        except KeyboardInterrupt:
            print("\nServer shutting down.")
            break
        except Exception as e:
            print(f"Error accepting connection: {e}")
            sys.stdout.flush()

# --- Main Execution Block ---
if __name__ == "__main__":
    ip_registration_thread = threading.Thread(target=register_ip_to_firestore)
    ip_registration_thread.daemon = True
    ip_registration_thread.start()

    receive_connections()

    server_socket_tcp.close()
    print("TCP Server socket closed.")
    sys.stdout.flush()
