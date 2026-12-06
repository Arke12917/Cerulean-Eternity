# Ending a connection from any thread, the same way on Windows and Linux.

import socket
import struct

# SO_LINGER with a zero wait: the close sends a reset instead of an orderly end.
# That is what a lost connection looks like to the client.
RESET_ON_CLOSE = struct.pack("ii", 1, 0)


# Ends the connection `conn` and wakes the thread that is reading it, so it can be called from any thread.
# A plain close does that on Windows.
# On Linux it leaves the connection open until the reading thread's read returns.
# Then the other end sees nothing and the thread lives on.
# A shutdown before the close does it on both.
# With `reset`, the client sees a reset (a lost connection) instead of an orderly end, and the reading thread is only woken.
def close_connection(conn: socket.socket, reset: bool = False) -> None:
    try:
        if reset:
            conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, RESET_ON_CLOSE)
        conn.shutdown(socket.SHUT_RD if reset else socket.SHUT_RDWR)
    except OSError:
        pass    # it is already closed or was never connected: only the close below is left to do
    conn.close()
