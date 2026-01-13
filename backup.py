import curses
from pypresence import Presence, types
import requests
import subprocess
import threading
import shutil
import sys
import time
import socket
import json
import os
import re
from urllib.parse import quote_plus

# --- Configuration ---
ITUNES_API_URL = "https://itunes.apple.com/search?term={}&media=music&limit=50"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
}
SOCKET_PATH = "/tmp/mpv_tui_socket"
META_FILE = "/tmp/music_tui_current"
CMD_FILE = "/tmp/music_tui_cmd"
ROFI_LIST_FILE = "/tmp/music_tui_list"
STATUS_FILE = "/tmp/music_tui_status"

# MPV Command
MPV_CMD = [
    "mpv",
    "--no-video",
    "--no-terminal",
    f"--input-ipc-server={SOCKET_PATH}", 
    "--keep-open=no",
    "--idle=no"
]

class DiscordRPC:
    def __init__(self):
        self.client_id = "1459610651390644295"
        self.rpc = None
        self.connected = False
        self.cached_song = None
        self.cached_paused = False
        self.last_attempt = 0
        self.retry_interval = 5
        self.start_time = None
        self.last_song_id = None
        self.try_connect()

    def try_connect(self):
        if time.time() - self.last_attempt < self.retry_interval: return False
        self.last_attempt = time.time()
        try:
            self.rpc = Presence(self.client_id)
            self.rpc.connect()
            self.connected = True
            return True
        except:
            self.connected = False
            return False

    def heartbeat(self):
        if not self.connected:
            if self.try_connect() and self.cached_song:
                self.update(self.cached_song, self.cached_paused)

    def update(self, song=None, paused=False):
        self.cached_song = song
        self.cached_paused = paused
        if not self.connected: return
        try:
            if not song: self.clear(); return
            track = song.get("track", "Unknown Track")
            artist = song.get("artist", "Unknown Artist")
            image_url = song.get("image", "music")
            duration = song.get("duration", 0) 
            song_url = song.get("url", "https://youtube.com")

            song_id = f"{track}-{artist}"
            if song_id != self.last_song_id:
                self.start_time = int(time.time())
                self.last_song_id = song_id

            start_ts, end_ts = (None, None)
            if not paused:
                start_ts = self.start_time
                if duration > 0: end_ts = self.start_time + duration

            buttons = [
                {"label": "🎧 Listen", "url": song_url},
                {"label": "📜 Lyrics", "url": f"https://www.google.com/search?q={quote_plus(track + ' ' + artist + ' lyrics')}"}
            ]

            self.rpc.update(
                activity_type=types.ActivityType.LISTENING,
                details=track,
                state=f"by {artist}",
                large_image=image_url,
                large_text=track,
                small_image="pause" if paused else "play",
                small_text="Paused" if paused else "Playing",
                start=start_ts,
                end=end_ts,
                buttons=buttons
            )
        except: self.connected = False

    def clear(self):
        self.cached_song = None
        if self.connected:
            try: self.rpc.clear()
            except: self.connected = False

class AudioPlayer:
    def __init__(self):
        self.process = None
        self.current_song = None
        self.is_playing = False
        self.rpc = DiscordRPC()
        self.is_paused = False
        self.manually_stopped = False
        if os.path.exists(SOCKET_PATH):
            try: os.remove(SOCKET_PATH)
            except: pass

    def update_metadata_file(self):
        content = f"{self.current_song.get('track')} - {self.current_song.get('artist')}" if self.current_song else "Not Playing"
        try:
            with open(META_FILE, "w") as f: f.write(content)
        except: pass

    def play(self, youtube_url, song_info):
        self.stop()
        self.manually_stopped = False
        song_info['url'] = youtube_url
        self.current_song = song_info
        self.rpc.update(song_info, paused=False)
        self.is_playing = True
        self.is_paused = False
        self.update_metadata_file()
        try:
            self.process = subprocess.Popen(MPV_CMD + [youtube_url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(0.3)
            if self.process.poll() is not None: self.is_playing = False; self.process = None
        except: self.is_playing = False

    def send_socket_command(self, command_list):
        if not os.path.exists(SOCKET_PATH): return
        try:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.connect(SOCKET_PATH)
            sock.sendall(json.dumps({"command": command_list}).encode() + b'\n')
            sock.close()
        except: pass

    def toggle_pause(self):
        self.is_paused = not self.is_paused
        self.rpc.update(self.current_song, paused=self.is_paused)
        if self.is_playing: self.send_socket_command(["cycle", "pause"])

    def stop(self):
        self.manually_stopped = True
        self.rpc.clear()
        if self.process:
            try: self.process.terminate(); self.process.wait(timeout=0.2)
            except: self.process.kill()
        self.process = None
        self.is_playing = False
        self.is_paused = False
        self.current_song = None
        self.update_metadata_file()
        if os.path.exists(SOCKET_PATH):
            try: os.remove(SOCKET_PATH)
            except: pass

    def check_status(self):
        self.rpc.heartbeat()
        if self.process:
            if self.process.poll() is not None:
                self.is_playing = False
                self.process = None
                return not self.manually_stopped
        return False

class MusicTUI:
    def __init__(self, stdscr):
        self.stdscr = stdscr
        self.player = AudioPlayer()
        self.results = []
        self.selected_index = 0
        self.search_term = ""
        self.status_message = "Press 's' to search (Use 'yt:' for YouTube mode)."
        self.loading = False
        self.autoplay = True
        self.loop_one = False
        self.mode = "SEARCH"
        
        curses.start_color()
        curses.use_default_colors()
        curses.curs_set(0)
        curses.init_pair(1, curses.COLOR_CYAN, -1)
        curses.init_pair(2, curses.COLOR_GREEN, -1)
        curses.init_pair(3, curses.COLOR_YELLOW, -1)
        curses.init_pair(4, curses.COLOR_BLACK, curses.COLOR_CYAN)
        curses.init_pair(5, curses.COLOR_WHITE, curses.COLOR_MAGENTA)
        curses.init_pair(6, curses.COLOR_RED, -1)
        self.run()

    def safe_addstr(self, y, x, text, attr=0):
        h, w = self.stdscr.getmaxyx()
        if y >= h or x >= w: return
        max_len = w - x - 1
        if len(text) > max_len: text = text[:max_len]
        try: self.stdscr.addstr(y, x, text, attr)
        except: pass

    # --- UPDATED: Fetch results directly from YouTube ---
    def fetch_youtube_search_results(self, query):
        try:
            # Fetch 15 results from YouTube
            cmd = ["yt-dlp", f"ytsearch15:{query}", "--print", 
                   "%(id)s:::%(title)s:::%(uploader)s:::%(thumbnail)s:::%(duration)s", 
                   "--flat-playlist", "--ignore-errors"]
            output = subprocess.check_output(cmd, stderr=subprocess.DEVNULL).decode('utf-8')
            
            new_results = []
            for line in output.splitlines():
                if ":::" not in line: continue
                parts = line.split(":::")
                if len(parts) < 3: continue
                
                vid_id, title, uploader = parts[0], parts[1], parts[2]
                thumb = parts[3] if len(parts) > 3 else None
                try: dur = int(float(parts[4])) 
                except: dur = 0

                new_results.append({
                    'track': title, 
                    'artist': uploader, 
                    'video_id': vid_id, # We have the ID directly!
                    'image': thumb,
                    'duration': dur,
                    'source': 'YouTube'
                })
            return new_results, None
        except Exception as e: return [], str(e)

    def fetch_itunes_results(self, query):
        try:
            url = ITUNES_API_URL.format(quote_plus(query))
            resp = requests.get(url, headers=HEADERS, timeout=5)
            resp.raise_for_status()
            data = resp.json()
            clean_results = []
            seen = set()
            for item in data.get('results', []):
                t, a = item.get('trackName', 'Unknown'), item.get('artistName', 'Unknown')
                art = item.get('artworkUrl100', '').replace('100x100', '600x600')
                dur = int(item.get('trackTimeMillis', 0) / 1000)
                key = f"{t.lower()}{a.lower()}"
                if key not in seen:
                    seen.add(key)
                    clean_results.append({'track': t, 'artist': a, 'image': art, 'duration': dur, 'source': 'iTunes'})
            return clean_results, None
        except Exception as e: return [], str(e)

    def fetch_youtube_mix(self, video_id):
        try:
            mix_url = f"https://www.youtube.com/watch?v={video_id}&list=RD{video_id}"
            cmd = ["yt-dlp", "--flat-playlist", "--playlist-end", "25", "--print", "%(id)s:::%(title)s:::%(uploader)s:::%(thumbnail)s:::%(duration)s", mix_url]
            output = subprocess.check_output(cmd, stderr=subprocess.DEVNULL).decode('utf-8')
            new_results = []
            seen = set()
            for line in output.splitlines():
                if ":::" not in line: continue
                parts = line.split(":::")
                if len(parts) < 3: continue
                vid, tit, up = parts[0], parts[1], parts[2]
                thumb = parts[3] if len(parts) > 3 else None
                try: dur = int(float(parts[4])) 
                except: dur = 0
                if vid != video_id and vid not in seen:
                    seen.add(vid)
                    new_results.append({'track': tit, 'artist': up, 'video_id': vid, 'image': thumb, 'duration': dur, 'source': 'Mix'})
            return new_results
        except: return []

    def get_youtube_url(self, query):
        try:
            cmd = ["yt-dlp", f"ytsearch1:{query} audio", "--print", "webpage_url", "--no-playlist", "--ignore-errors"]
            return subprocess.check_output(cmd, stderr=subprocess.DEVNULL, timeout=12).decode('utf-8').strip()
        except: return None

    def draw_screen(self):
        self.stdscr.clear()
        h, w = self.stdscr.getmaxyx()
        
        display_mode = self.mode
        if self.mode == "RADIO":
             if self.player.current_song: display_mode = f"RADIO: {self.player.current_song.get('track', 'Mix')}"

        title = f" ARCH MUSIC TUI | Search: {self.search_term}"
        self.stdscr.attron(curses.color_pair(4))
        self.stdscr.move(0, 0); self.stdscr.clrtoeol()
        self.safe_addstr(0, 0, title, curses.color_pair(4))
        
        ap_text = f" [{display_mode}] " + ("[NO AUTOPLAY] " if not self.autoplay else "") + ("[LOOP:1] " if self.loop_one else "")
        self.safe_addstr(0, len(title) + 1, ap_text, curses.color_pair(5) if self.mode == "RADIO" else curses.color_pair(4))
        
        controls = "Controls: [Space]Pause [n]Next [l]Loop [b]Back [x]Stop [s]Search (Type 'yt: query' for local)"
        self.safe_addstr(1, 0, controls, curses.color_pair(3))
        self.stdscr.attroff(curses.color_pair(4))

        max_rows = h - 5
        if max_rows > 0:
            start = max(0, self.selected_index - max_rows // 2)
            end = min(len(self.results), start + max_rows)
            for i, idx in enumerate(range(start, end)):
                item = self.results[idx]
                # Show [YT] tag if from YouTube so user knows
                src_tag = "[YT]" if item.get('source') == 'YouTube' else ""
                line = f"{src_tag} {item['track']} - {item['artist']}"

                attr = 0
                is_current = self.player.current_song and self.player.current_song['track'] == item['track']
                if idx == self.selected_index: prefix = "> "; attr = curses.color_pair(1) | curses.A_BOLD
                elif is_current: prefix = "* "; attr = curses.color_pair(2)
                else: prefix = "  "
                self.safe_addstr(i + 3, 2, f"{prefix}{line}", attr)

        status_y = h - 1
        if self.loading: self.safe_addstr(status_y, 0, f"[ ... {self.status_message} ... ]", curses.color_pair(3))
        elif self.player.is_playing:
            s = self.player.current_song
            status = "[PAUSED]" if self.player.is_paused else "[PLAYING]"
            self.safe_addstr(status_y, 0, f"{status} {s['track']} - {s.get('artist','')}", curses.color_pair(6) | curses.A_BOLD if self.player.is_paused else curses.color_pair(2))
        else: self.safe_addstr(status_y, 0, self.status_message, curses.color_pair(3))
        self.stdscr.refresh()

    def custom_input(self):
        curses.curs_set(1)
        buffer = []
        while True:
            self.stdscr.move(0, 0); self.stdscr.attron(curses.color_pair(4)); self.stdscr.clrtoeol()
            self.safe_addstr(0, 0, " Search: " + "".join(buffer), curses.color_pair(4))
            self.stdscr.attroff(curses.color_pair(4))
            key = self.stdscr.getch()
            if key in [10, 13]: break
            elif key == 27: curses.curs_set(0); return None
            elif key in [curses.KEY_BACKSPACE, 127]: 
                if buffer: buffer.pop()
            elif 32 <= key <= 126: buffer.append(chr(key))
        curses.curs_set(0)
        return "".join(buffer)

    def perform_search(self):
        query = self.custom_input()
        if not query: self.draw_screen(); return
        
        self.search_term = query
        self.loading = True
        self.mode = "SEARCH"
        self.draw_screen()
        
        # --- NEW LOGIC ---
        # 1. Check if user typed "yt: query"
        if query.lower().startswith("yt:"):
            clean_query = query[3:].strip()
            self.status_message = f"Searching YouTube for '{clean_query}'..."
            self.draw_screen()
            results, err = self.fetch_youtube_search_results(clean_query)
            
        else:
            # 2. Try iTunes first
            self.status_message = "Searching iTunes..."
            self.draw_screen()
            results, err = self.fetch_itunes_results(query)
            
            # 3. If iTunes empty, Fallback to YouTube
            if not err and len(results) == 0:
                self.status_message = "iTunes empty. Falling back to YouTube..."
                self.draw_screen()
                results, err = self.fetch_youtube_search_results(query)

        self.loading = False
        if err: self.status_message = "Error."
        elif not results:
            self.status_message = "No songs found (tried iTunes & YouTube)."
            self.results = []
        else:
            self.results = results
            self.selected_index = 0
            self.status_message = f"Found {len(results)} songs."

    def play_selection(self, song_item=None):
        selected = song_item if song_item else (self.results[self.selected_index] if self.results else None)
        if not selected: return

        self.loading = True
        self.status_message = f"Fetching: {selected['track']}..."
        self.draw_screen()
        
        def _bg():
            url = None
            # If we already have video_id (from YouTube search), use it directly!
            if 'video_id' in selected:
                url = f"https://www.youtube.com/watch?v={selected['video_id']}"
            else:
                # iTunes result: Find video ID now
                q = f"{selected['track']} {selected['artist']} audio"
                url = self.get_youtube_url(q)
                if url: selected['video_id'] = re.search(r'v=([a-zA-Z0-9_-]{11})', url).group(1)

            if url:
                self.loading = False
                self.player.play(url, selected)
                time.sleep(1.0)
                if not self.player.is_playing and self.autoplay:
                     self.handle_smart_navigation(explicit_prev_song=selected)
            else:
                self.loading = False; self.handle_smart_navigation(explicit_prev_song=selected)

        threading.Thread(target=_bg, daemon=True).start()

    def start_smart_radio(self, prev_song):
        self.loading = True
        self.status_message = "Generating Smart Radio..."
        self.draw_screen()
        def _bg_smart():
            mix_found = False
            if 'video_id' in prev_song:
                self.status_message = "Fetching YouTube Recommendations..."
                mix = self.fetch_youtube_mix(prev_song['video_id'])
                if mix: self.results = mix; self.mode = "RADIO"; self.selected_index = 0; mix_found = True
            
            self.loading = False
            if mix_found: self.play_selection()
            else: self.status_message = "Radio generation failed."
        threading.Thread(target=_bg_smart, daemon=True).start()

    def handle_smart_navigation(self, explicit_prev_song=None):
        prev = explicit_prev_song if explicit_prev_song else self.player.current_song
        if not prev: return
        if self.mode == "SEARCH": self.start_smart_radio(prev)
        elif self.mode == "RADIO":
            if self.selected_index < len(self.results) - 1: self.selected_index += 1; self.play_selection()
            else: self.start_smart_radio(prev)

    def skip_next(self):
        last = self.player.current_song
        if last: self.player.stop(); self.handle_smart_navigation(explicit_prev_song=last)
        else: self.play_selection()

    def skip_prev(self):
        if self.selected_index > 0: self.selected_index -= 1; self.play_selection()

    def check_external_commands(self):
            if not os.path.exists(CMD_FILE): return
            try:
                with open(CMD_FILE, "r") as f: cmd = f.read().strip()
                if os.path.exists(CMD_FILE): os.remove(CMD_FILE)
                if not cmd: return
                parts = cmd.split(":", 1)
                if parts[0] == "SEARCH":
                    query = parts[1]
                    self.search_term = query
                    self.draw_screen()
                    if query.startswith("yt:"): self.results, _ = self.fetch_youtube_search_results(query[3:])
                    else:
                        self.results, _ = self.fetch_itunes_results(query)
                        if not self.results: self.results, _ = self.fetch_youtube_search_results(query)
                    self.mode = "SEARCH"; self.selected_index = 0
                    with open(ROFI_LIST_FILE, "w") as f:
                        for item in self.results: f.write(f"{item['track']} - {item['artist']}\n")
                    with open(STATUS_FILE, "w") as f: f.write("DONE")
                elif parts[0] == "PLAY_INDEX":
                    idx = int(parts[1])
                    if 0 <= idx < len(self.results): self.selected_index = idx; self.play_selection()
                elif parts[0] == "TOGGLE_LOOP": self.loop_one = not self.loop_one
            except: 
                 if not os.path.exists(STATUS_FILE): 
                     with open(STATUS_FILE, "w") as f: f.write("ERROR")

    def run(self):
        self.stdscr.timeout(100) 
        while True:
            self.check_external_commands()
            if self.player.check_status():
                if self.loop_one and self.player.current_song: self.play_selection(self.player.current_song)
                elif self.autoplay: self.handle_smart_navigation()
            self.draw_screen()
            try: key = self.stdscr.getch()
            except KeyboardInterrupt: break
            if key == curses.ERR: continue
            if key == ord('q'): self.player.stop(); break
            elif key == curses.KEY_UP:
                if self.selected_index > 0: self.selected_index -= 1
            elif key == curses.KEY_DOWN:
                if self.selected_index < len(self.results) - 1: self.selected_index += 1
            elif key == ord('s') or key == ord('/'): self.player.stop(); self.perform_search()
            elif key in [10, 13, curses.KEY_ENTER]: self.play_selection()
            elif key == ord(' '): self.player.toggle_pause()
            elif key == ord('n'): self.skip_next()
            elif key == ord('b'): self.skip_prev()
            elif key == ord('x'): self.player.stop()
            elif key == ord('a'): self.autoplay = not self.autoplay
            elif key == ord('l'): self.loop_one = not self.loop_one

def main():
    if not shutil.which("yt-dlp"): print("Error: yt-dlp is required."); return
    if not shutil.which("mpv"): print("Error: mpv is required."); return
    try: curses.wrapper(MusicTUI)
    except Exception as e: print(f"Error: {e}")

if __name__ == "__main__":
    main()