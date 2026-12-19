
import tkinter as tk
from tkinter import messagebox
import serial
import serial.tools.list_ports

# Change this to your ESP32 COM port
COM_PORT = "COM7"
BAUD_RATE = 115200

# Connect to ESP32
try:
    esp = serial.Serial(COM_PORT, BAUD_RATE, timeout=1)
except serial.SerialException as e:
    esp = None
    print("Connection error:", e)


def send_command(command):
    if esp is None or not esp.is_open:
        messagebox.showerror(
            "Connection Error",
            "ESP32 is not connected. Check the COM port."
        )
        return

    try:
        esp.write((command + "\n").encode())
        status_label.config(text="Sent: " + command)
    except serial.SerialException as e:
        messagebox.showerror("Serial Error", str(e))


def close_app():
    if esp and esp.is_open:
        esp.close()
    root.destroy()


root = tk.Tk()
root.title("ESP32 LED Control Panel")
root.geometry("420x480")
root.resizable(False, False)
root.configure(bg="#20242c")

title = tk.Label(
    root,
    text="ESP32 LED CONTROL",
    font=("Arial", 20, "bold"),
    fg="white",
    bg="#20242c"
)
title.pack(pady=20)


def create_led_section(color_name, led_number, color):
    frame = tk.Frame(root, bg="#303641", padx=15, pady=12)
    frame.pack(fill="x", padx=25, pady=8)

    label = tk.Label(
        frame,
        text=color_name + " LED",
        font=("Arial", 14, "bold"),
        fg=color,
        bg="#303641"
    )
    label.pack(side="left")

    tk.Button(
        frame,
        text="ON",
        width=7,
        bg=color,
        fg="white",
        command=lambda: send_command(led_number + " on")
    ).pack(side="right", padx=5)

    tk.Button(
        frame,
        text="OFF",
        width=7,
        command=lambda: send_command(led_number + " off")
    ).pack(side="right", padx=5)


create_led_section("GREEN", "1", "#16a34a")
create_led_section("YELLOW", "2", "#ca9a06")
create_led_section("RED", "3", "#dc2626")


# All LED controls
all_frame = tk.Frame(root, bg="#20242c")
all_frame.pack(pady=20)

tk.Button(
    all_frame,
    text="ALL ON",
    width=12,
    bg="#2563eb",
    fg="white",
    font=("Arial", 11, "bold"),
    command=lambda: send_command("all on")
).pack(side="left", padx=8)

tk.Button(
    all_frame,
    text="ALL OFF",
    width=12,
    bg="#555b66",
    fg="white",
    font=("Arial", 11, "bold"),
    command=lambda: send_command("all off")
).pack(side="left", padx=8)


status_label = tk.Label(
    root,
    text="Ready",
    fg="#d1d5db",
    bg="#20242c",
    font=("Arial", 10)
)
status_label.pack(pady=15)

root.protocol("WM_DELETE_WINDOW", close_app)

root.mainloop()
