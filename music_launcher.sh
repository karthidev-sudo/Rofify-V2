#!/bin/bash

# --- Configuration ---
SOCKET="/tmp/mpv_tui_socket"
META_FILE="/tmp/music_tui_current"
SCRIPT_PATH="$HOME/Poookieeee/tuify/backup.py" 

CMD_FILE="/tmp/music_tui_cmd"
LIST_FILE="/tmp/music_tui_list"
STATUS_FILE="/tmp/music_tui_status"

# --- THEME (Modern Glassy & Rounded) ---
ROFI_THEME='
* {
    /* Catppuccin Mocha Palette */
    bg:          #1e1e2eCC;        /* Dark Blue with 80% Opacity */
    bg-alt:      #cdd6f4;        /* Darker solid background */
    fg:          #cdd6f4;          /* Text White */
    accent:      #cba6f7;          /* Purple Accent */
    urgent:      #f38ba8;          /* Red for "Stop" */
    
    background-color: transparent;
    text-color:       @fg;
    font:             "JetBrainsMono Nerd Font Bold 11";
}

window {
    width:            500px;
    background-color: @bg;
    border:           2px;
    border-color:     @accent;
    border-radius:    16px;
    padding:          15px;
}

mainbox {
    children: [ inputbar, message, listview ];
    spacing:  10px;
}

/* --- Input Bar --- */
inputbar {
    background-color: @bg-alt;
    text-color:       @fg;
    border-radius:    10px;
    padding:          12px;
    children:         [ prompt, entry ];
}

prompt {
    background-color: @accent;
    text-color:       #11111b; /* Dark text on accent bg */
    padding:          0 10px 0 10px;
    border-radius:    6px;
    margin:           0 10px 0 0;
}

entry {
    placeholder:      "Type to search...";
    placeholder-color: #585b70;
}

/* --- Message / Status Box --- */
message {
    background-color: #313244;
    border-radius:    10px;
    padding:          10px;
    margin:           5px 0 5px 0;
}
textbox {
    text-color:       @accent;
    horizontal-align: 0.5; /* Center align status text */
}

/* --- List View --- */
listview {
    lines:            7;
    columns:          1;
    scrollbar:        false;
    spacing:          6px; /* Gaps between items */
    margin:           5px 0 0 0;
}

element {
    padding:          10px;
    border-radius:    10px;
    background-color: transparent;
    text-color:       @fg;
    spacing:          10px;
}

element selected {
    background-color: @accent;
    text-color:       #11111b; /* Dark text on selection */
}

element-text {
    vertical-align:   0.5;
    background-color: inherit;
    text-color:       inherit;
}

element-icon {
    size:             24px;
    background-color: transparent;
}
'

rofi_cmd() {
    rofi -dmenu -i -theme-str "$ROFI_THEME" "$@"
}

# --- 1. Launch Logic ---
if ! pgrep -f "python.*backup.py" > /dev/null; then
    CHOSEN=$(echo -e "󰐊 Launch Player" | rofi_cmd -p "Music" -mesg "Player is Offline")
    if [ "$CHOSEN" == "󰐊 Launch Player" ]; then
        hyprctl dispatch exec "[workspace 10 silent; nofocus] kitty --class music_tui -e bash -c 'source ~/Poookieeee/tuify/venv/bin/activate && python \"$SCRIPT_PATH\"'"
        notify-send "Music Daemon" "🚀 Started"
    fi
    exit 0
fi

# --- 2. Get Metadata ---
NOW_PLAYING=$( [ -f "$META_FILE" ] && cat "$META_FILE" || echo "Nothing Playing" )

# --- 3. Control Menu ---
# Added "Toggle Loop" to the list below
CHOSEN=$(echo -e "  Search Music\n󰐎  Play / Pause\n󰒭  Next Track\n󰒮  Previous\n󰑇  Toggle Loop\n󰨜  Open TUI\n󰗼  Stop & Exit" | rofi_cmd -p "HUD" -mesg "󰎆  $NOW_PLAYING")

case "$CHOSEN" in
    "  Search Music")
        QUERY=$(rofi_cmd -p "Search" -mesg "Enter song name:")
        if [ -n "$QUERY" ]; then
            rm -f "$STATUS_FILE" "$LIST_FILE"
            
            echo "SEARCH:$QUERY" > "$CMD_FILE"
            notify-send -u low "Music Search" "Searching for '$QUERY'..."
            
            for i in {1..80}; do 
                [ -f "$STATUS_FILE" ] && break
                sleep 0.1
            done
            
            if [ -f "$LIST_FILE" ]; then
                SELECTED_INDEX=$(cat "$LIST_FILE" | rofi_cmd -p "Results" -format d -mesg "Select a song to play:")
                if [ -n "$SELECTED_INDEX" ]; then
                    PY_INDEX=$((SELECTED_INDEX - 1))
                    echo "PLAY_INDEX:$PY_INDEX" > "$CMD_FILE"
                    notify-send "Music" "Buffering track..."
                fi
            else
                notify-send "Error" "Search timed out or no results."
            fi
        fi
        ;;
    "󰐎  Play / Pause") echo '{ "command": ["cycle", "pause"] }' | socat - "$SOCKET" ;;
    "󰒭  Next Track")   echo '{ "command": ["stop"] }' | socat - "$SOCKET" ;;
    "󰒮  Previous")     echo '{ "command": ["seek", "0", "absolute"] }' | socat - "$SOCKET" ;;
    
    # --- NEW: Loop Command ---
    "󰑇  Toggle Loop")  echo "TOGGLE_LOOP" > "$CMD_FILE"; notify-send "Music" "Loop Toggled" ;;
    
    "󰨜  Open TUI")     hyprctl dispatch focuswindow "class:^music_tui$" ;;
    "󰗼  Stop & Exit")  pkill -f "python.*backup.py"; rm -f /tmp/music_tui*; notify-send "Music" "Stopped" ;;
esac