import socket
import threading
import os
import mimetypes
import json
from datetime import datetime
import uuid
from queue import Queue

# --- Configuration ---
HOST = "127.0.0.1"
PORT = 8080
MAX_THREADS = 10
RESOURCES_DIR = "resources"
UPLOADS_DIR = os.path.join(RESOURCES_DIR, "uploads")
BUFFER_SIZE = 8192

# Thread pool and connection queue
thread_pool = []
connection_queue = Queue()

# Logging utility
def log(message):
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {message}")

# --- Helper Functions ---

def get_mime_type(file_path):
    if file_path.endswith(".html"):
        return "text/html; charset=utf-8"
    elif file_path.endswith(".txt"):
        return "text/plain; charset=utf-8"
    elif file_path.endswith(".json"):
        return "application/json; charset=utf-8"
    elif file_path.endswith(".png"):
        return "image/png"
    elif file_path.endswith(".jpg") or file_path.endswith(".jpeg"):
        return "image/jpeg"
    else:
        return "application/octet-stream"

def sanitize_path(path):
    # Handle root path - serve index.html by default
    if path == "/" or path == "":
        path = "index.html"
    
    # Remove leading slash
    path = path.lstrip("/")
    
    # Prevent directory traversal
    path = os.path.normpath(path)
    if ".." in path:
        return None
    
    # Join with RESOURCES_DIR
    full_path = os.path.join(RESOURCES_DIR, path)
    
    log(f"Requested path: {path} -> Full path: {full_path}")
    
    return full_path

def handle_get(client_conn, path):
    file_path = sanitize_path(path)
    if not file_path:
        response = "HTTP/1.1 403 Forbidden\r\n\r\n403 Forbidden - Invalid Path"
        client_conn.sendall(response.encode())
        return
        
    if not os.path.exists(file_path):
        response = f"HTTP/1.1 404 Not Found\r\n\r\n404 Not Found - File '{path}' not found"
        client_conn.sendall(response.encode())
        log(f"File not found: {file_path}")
        return

    if os.path.isdir(file_path):
        # Try to serve index.html from the directory
        index_file = os.path.join(file_path, "index.html")
        if os.path.exists(index_file):
            file_path = index_file
        else:
            response = "HTTP/1.1 403 Forbidden\r\n\r\n403 Forbidden - Directory listing not allowed"
            client_conn.sendall(response.encode())
            return

    mime_type = get_mime_type(file_path)

    try:
        with open(file_path, "rb") as f:
            content = f.read()

        headers = [
            "HTTP/1.1 200 OK",
            f"Content-Type: {mime_type}",
            f"Content-Length: {len(content)}",
            f"Date: {datetime.utcnow().strftime('%a, %d %b %Y %H:%M:%S GMT')}",
            "Server: Multi-threaded HTTP Server",
            "Connection: close",
            "\r\n"
        ]
        client_conn.sendall("\r\n".join(headers).encode() + content)
        log(f"Served file: {file_path} ({len(content)} bytes)")
    except Exception as e:
        log(f"Error reading file {file_path}: {e}")
        response = "HTTP/1.1 500 Internal Server Error\r\n\r\n500 Internal Server Error"
        client_conn.sendall(response.encode())

def handle_post(client_conn, body):
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        response = "HTTP/1.1 400 Bad Request\r\n\r\nInvalid JSON"
        client_conn.sendall(response.encode())
        return

    # Ensure uploads directory exists
    os.makedirs(UPLOADS_DIR, exist_ok=True)

    filename = f"upload_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.json"
    file_path = os.path.join(UPLOADS_DIR, filename)
    with open(file_path, "w") as f:
        json.dump(data, f, indent=2)

    response_body = json.dumps({
        "status": "success",
        "message": "File created successfully",
        "filepath": f"uploads/{filename}"
    })
    headers = [
        "HTTP/1.1 201 Created",
        "Content-Type: application/json",
        f"Content-Length: {len(response_body)}",
        f"Date: {datetime.utcnow().strftime('%a, %d %b %Y %H:%M:%S GMT')}",
        "Server: Multi-threaded HTTP Server",
        "Connection: close",
        "\r\n"
    ]
    client_conn.sendall("\r\n".join(headers).encode() + response_body.encode())
    log(f"Created file: {file_path}")

def handle_client(client_conn, client_addr):
    log(f"Connection from {client_addr}")
    try:
        data = client_conn.recv(BUFFER_SIZE).decode()
        if not data:
            return
        lines = data.split("\r\n")
        request_line = lines[0].split()
        
        if len(request_line) < 3:
            response = "HTTP/1.1 400 Bad Request\r\n\r\nBad Request"
            client_conn.sendall(response.encode())
            return
            
        method, path, version = request_line
        log(f"{method} {path}")
        
        headers = {}
        for line in lines[1:]:
            if ": " in line:
                key, value = line.split(": ", 1)
                headers[key] = value

        if method == "GET":
            handle_get(client_conn, path)
        elif method == "POST":
            content_type = headers.get("Content-Type", "")
            if "application/json" not in content_type:
                response = "HTTP/1.1 415 Unsupported Media Type\r\n\r\nOnly JSON allowed"
                client_conn.sendall(response.encode())
            else:
                body = data.split("\r\n\r\n", 1)[1] if "\r\n\r\n" in data else ""
                handle_post(client_conn, body)
        else:
            response = "HTTP/1.1 405 Method Not Allowed\r\n\r\nMethod Not Allowed"
            client_conn.sendall(response.encode())
    except Exception as e:
        log(f"Error handling request from {client_addr}: {e}")
        response = "HTTP/1.1 500 Internal Server Error\r\n\r\nInternal Server Error"
        try:
            client_conn.sendall(response.encode())
        except:
            pass
    finally:
        client_conn.close()

def worker():
    while True:
        client_conn, client_addr = connection_queue.get()
        if client_conn is None:
            break
        handle_client(client_conn, client_addr)
        connection_queue.task_done()

def start_server():
    log(f"HTTP Server starting on {HOST}:{PORT}")
    
    # Ensure directories exist
    os.makedirs(RESOURCES_DIR, exist_ok=True)
    os.makedirs(UPLOADS_DIR, exist_ok=True)
    
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((HOST, PORT))
        server.listen(50)
        log(f"Thread pool size: {MAX_THREADS}")
        log(f"Serving files from '{RESOURCES_DIR}'")
        log(f"Access the dashboard at: http://{HOST}:{PORT}/")
        
        # Start thread pool
        for _ in range(MAX_THREADS):
            t = threading.Thread(target=worker, daemon=True)
            t.start()
            thread_pool.append(t)

        try:
            while True:
                client_conn, client_addr = server.accept()
                connection_queue.put((client_conn, client_addr))
        except KeyboardInterrupt:
            log("Shutting down server...")
        finally:
            for _ in range(MAX_THREADS):
                connection_queue.put((None, None))
            for t in thread_pool:
                t.join()

if __name__ == "__main__":
    start_server()