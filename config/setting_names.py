"""Plain names for the dashboard's Settings page (pure data, no project imports).

`NAMES`: setting key -> name. The keys on the Run page take theirs from
`registry.QUICK`, so a setting is called the same on both pages.
`SECTIONS`: the hand-written sections (config/registry.py has the others):
section -> (label, note). A note is HTML for the reader of the page: what the
section does, no file names and no history.
`registry.layout()` serves both; tests/test_settings_layout.py checks that every
setting of the form has a name.
"""

NAMES = {
    # tapping
    "TAP_HUMANIZE_ENABLED": "Vary press length",
    "TAP_HOLD_MS": "Tap press time",
    "TAP_HOLD_VARIANCE_PCT": "Press time variation",
    "TAP_JITTER_PX": "Tap position variation",
    "INPUT_METHOD": "How taps are sent",
    "INPUT_MIN_GAP_MS": "Gap between taps",
    # adb
    "DEVICE": "Main device address",
    "ADB_AUTO_CONNECT": "Connect to the device by itself",
    "ADB_CONNECT_TIMEOUT": "Connection timeout",
    "ADB_MAX_RETRIES": "Connection retries",
    "ADB_SCAN_PORTS": "Fallback ports",
    "EMULATOR_GRPC_DISCOVERY_FILE": "Emulator gRPC discovery file",
    # startup_defaults
    "gem_statistics_enabled": "Freebie gem statistics",
    "screenshot_visible": "Show the game screen card",
    "detect_level_enabled": "Read the level",
    "detect_floor_enabled": "Track the floor",
    "STAR_CATCHER_ENABLED": "Catch stars from the start",
    # detect_level
    "DETECT_LEVEL_ROI": "Level area",
    "DETECT_LEVEL_THRESHOLD": "Level digit match score",
    "DETECT_LEVEL_NMS_MIN_DX_PX": "Smallest gap between level digits",
    "DETECT_LEVEL_LOG_LEVEL": "Level log",
    # detect_floor
    "DETECT_FLOOR_ROI": "Floor comparison area",
    "DETECT_FLOOR_INTERVAL_S": "Time between floor checks",
    "DETECT_FLOOR_MAX_DIST": "Largest floor difference",
    "DETECT_FLOOR_MARGIN": "Lead over the next floor",
    "DETECT_FLOOR_LEARN": "Learn floor pictures",
    "DETECT_FLOOR_LOG_LEVEL": "Floor log",
    # workflows
    "WF_INTERVAL_VARIANCE_PCT": "Timer variation",
    "WORKFLOWS_TAP_JITTER_PX": "Workflow tap variation",
    "WORKFLOWS_SCREEN_REUSE_AGE_S": "Reuse a screenshot for",
    "WORKFLOWS_BUSY_RETRY_S": "Retry when the game is busy",
    "WORKFLOWS_MAX_IF_DEPTH": "Nested If blocks",
    "WORKFLOWS_LOG_LEVEL": "Workflow log",
    # running_detection
    "RUNNING_ROI": "Game running area",
    "RUNNING_MATCH_THRESHOLD": "Game running match score",
    "RUNNING_LOG_LEVEL": "Game running log",
    # freebies
    "FREEBIES_GAUGE_TRIGGER": "Visit the Store at gauge level",
    "FREEBIES_CLAIM_ROI": "Store list area",
    "FREEBIES_MATCH_THRESHOLD": "Freebies match score",
    "FREEBIES_SCROLL_ATTEMPTS": "Scrolls to find the Freebie Pack",
    "FREEBIES_SCROLL_TO_TOP_COUNT": "Scrolls to reach the top",
    "FREEBIES_POST_OPEN_DELAY_S": "Wait for the Store to open",
    "FREEBIES_TAP_JITTER_PX": "Freebies tap variation",
    "FREEBIES_DIAMONDS_PER_CLAIM": "Gems per freebie claim",
    "FREEBIES_LOG_LEVEL": "Freebies log",
    "FREEBIES_CLOSE_ROI": "Store close button area",
    "FREEBIES_CLOSE_TEMPLATE": "Store close button picture",
    "FREEBIES_POST_CLAIM_DELAY_S": "Wait after claiming freebies",
    # notices
    "NOTICES_SCREEN_REUSE_AGE_S": "Notice screenshot age",
    "NOTICES_DETECT_ROI": "Notice area",
    "NOTICES_TEMPLATE_GLOB": "Notice frame pictures",
    "NOTICES_MATCH_THRESHOLD": "Notice match score",
    "NOTICES_TAP_X": "Notice tap position X",
    "NOTICES_TAP_Y": "Notice tap position Y",
    "NOTICES_TAP_JITTER_PX": "Notice tap variation",
    "NOTICES_POST_CLICK_DELAY_S": "Wait after a notice tap",
    "NOTICES_MAX_PER_CYCLE": "Notices per run",
    "NOTICES_MAX_ARCHIVE_MB": "Storage for saved notices",
    "NOTICES_LOG_LEVEL": "Notices log",
    # founders
    "FOUNDERS_MAX_CLAIMS_PER_CYCLE": "Founders claims per run",
    "FOUNDERS_DETECT_ROI": "Founders crate area",
    "FOUNDERS_TAP_JITTER_PX": "Founders tap variation",
    "FOUNDERS_LOG_LEVEL": "Founders log",
    # flight_recorder
    "FLIGHT_RECORDER_ENABLED": "Record for incidents",
    "FLIGHT_RECORDER_SECONDS": "Recording length",
    "FLIGHT_RECORDER_MAX_FRAMES": "Most frames kept",
    "FLIGHT_RECORDER_MAX_MB": "Recording memory",
    "FLIGHT_RECORDER_AUTO_DUMP": "Save when a workflow aborts",
    "FLIGHT_RECORDER_INCIDENTS_KEEP": "Incidents to keep",
    # stuck_guard
    "STUCK_GUARD_MODE": "When the bot looks stuck",
    "STUCK_GUARD_REPEAT_TAPS": "Repeated taps limit",
    "STUCK_GUARD_REPEAT_WINDOW_S": "Repeated taps window",
    "STUCK_GUARD_SAME_DIFF": "Unchanged screen tolerance",
    "STUCK_GUARD_LOOP_TAPS": "Tap loop limit",
    "STUCK_GUARD_LOOP_WINDOW_S": "Tap loop window",
    "STUCK_GUARD_STEP_REPEATS": "Repeated steps limit",
    "STUCK_GUARD_STEP_FAILS": "Failed steps limit",
    "STUCK_GUARD_STEP_WINDOW_S": "Failed steps window",
    "STUCK_GUARD_NO_PROGRESS_MIN": "No known screen for",
    # emulator
    "EMULATOR_RESTART_ENABLED": "Restart BlueStacks by itself",
    "EMULATOR_RESTART_INTERVAL_H": "Restart after running for",
    "EMULATOR_RESTART_MEMORY_GB": "Restart at memory use",
    "EMULATOR_RESTART_CHECK_S": "Time between emulator checks",
    "EMULATOR_HD_PLAYER_PATH": "BlueStacks program path",
    "EMULATOR_INSTANCE": "BlueStacks instance",
    "EMULATOR_GAME_PACKAGE": "Game package name",
    "EMULATOR_BOOT_TIMEOUT_S": "Emulator start timeout",
    # items
    "ITEMS_ENABLED": "Use items",
    "ITEMS_KEEP_RUNNING": "Items to keep running",
    "ITEMS_RESERVE": "Items to hold back",
    "ITEMS_STRAWBERRIES_WHEN_UNCAPPED": "Strawberries while the level can rise",
    "ITEMS_USE_BLUE_COW": "Use Blue Cow at once",
    "ITEMS_OPEN_CHESTS": "Open item chests",
    "ITEMS_OPEN_RELICS": "Open relic chests",
    "ITEMS_CHESTS_INTERVAL_S": "Time between chest openings",
    "ITEMS_COMBINE_SKILL_BITS": "Combine Skill Bits",
    "ITEMS_SKILL_TREE": "Spend Skill Points",
    "ITEMS_SKILL_TREE_INTERVAL_S": "Time between Skill Tree visits",
    "ITEMS_SKILL_TREE_DRY_RUN": "Skill Tree: only log",
    # lootbug
    "LOOTBUG_DETECT_ROI": "Lootbug area",
    "LOOTBUG_MATCH_THRESHOLD": "Lootbug match score",
    "LOOTBUG_TAP_JITTER_PX": "Lootbug tap variation",
    "LOOTBUG_POST_CLICK_DELAY_S": "Wait for the Buy box",
    "LOOTBUG_BUY_RETRY_S": "Time between Buy tries",
    "LOOTBUG_BUY_MAX_ATTEMPTS": "Buy tries",
    "LOOTBUG_BONUS_BUY_TEMPLATE": "Buy button picture",
    "LOOTBUG_BONUS_BUY_ROI": "Buy button area",
    "LOOTBUG_BONUS_TAP_JITTER_PX": "Buy tap variation",
    "LOOTBUG_CLOSE_POPUP": "Close the popup afterwards",
    "LOOTBUG_POPUP_CLOSE_TEMPLATE": "Popup close button picture",
    "LOOTBUG_POPUP_CLOSE_ROI": "Popup close button area",
    "LOOTBUG_BANK_TEMPLATE": "Banked Lootbugs picture",
    "LOOTBUG_BANK_ROI": "Banked Lootbugs area",
    "LOOTBUG_BANK_THRESHOLD": "Banked Lootbugs match score",
    "LOOTBUG_LOG_LEVEL": "Lootbug log",
    # screenshot_viewer, screenshot_capture
    "SCREENSHOT_VIEWER_FILES": "Screenshots to show",
    "SCREENSHOT_CAPTURE_ATTEMPTS": "Screenshot tries",
    "SCREENSHOT_RETRY_DELAY_S": "Pause between screenshot tries",
    "SCREENSHOT_LOG_LEVEL": "Screenshot log",
    "SCREENSHOT_LOG_CACHE_HITS": "Log reused screenshots",
    "SCREENSHOT_CAPTURE_METHOD": "How screenshots are taken",
    # scroll
    "SCROLL_DEFAULT_AREA": "Scroll area",
    "SCROLL_DEFAULT_SPEED": "Scroll speed",
    "SCROLL_DURATION_SLOW_MS": "Slow scroll: time",
    "SCROLL_DURATION_MID_MS": "Medium scroll: time",
    "SCROLL_DURATION_FAST_MS": "Fast scroll: time",
    "SCROLL_DISTANCE_SLOW_PX": "Slow scroll: distance",
    "SCROLL_DISTANCE_MID_PX": "Medium scroll: distance",
    "SCROLL_DISTANCE_FAST_PX": "Fast scroll: distance",
    "SCROLL_EDGE_PADDING_PX": "Distance from the edges",
    "SCROLL_LOG_LEVEL": "Scroll log",
    # stocks, bombs
    "stocks.start": "Start pulsing at",
    "stocks.band": "Bombs to spare: margin",
    "BOMB_EXCESS_CLEAR": "Use Bombs to spare in own workflows",
    "BOMB_DESTRUCT_MIN": "Megabomb and Infinity count as empty below",
    # mine_holds
    "MINE_HOLDS_MIN_FLOOR": "Hold the mine from floor",
    "MINE_HOLDS_FRAMES": "Picture used for mine holds",
    "MINE_HOLDS_MS": "Length of one hold",
    # transmute_hold
    "TRANSMUTE_HOLD_HAND_PRESS_MS": "Fire press time",
    "TRANSMUTE_HOLD_PHASE_LATENCY_MS": "Time from tap to landing",
    "GAME_SPEED": "Game speed",
    "STATS_EXPORT_GAME_SPEED": "Measure the game speed",
    "TRANSMUTE_HOLD_PULSE_TIMING": "Pulse timing",
    "TRANSMUTE_REACT_FROM": "React from floor",
    "TRANSMUTE_REACT_PREDICT": "React: tap ahead of the refill",
    "TRANSMUTE_REACT_AIM_MS": "React: Fire tap after the refill",
    "TRANSMUTE_REACT_CLICK_AIM_MS": "React: first click after the landing",
    "TRANSMUTE_HOLD_PULSE_OFFSET_MS": "Transmuter against Plenty",
    "TRANSMUTE_HOLD_CLICKS_DELAY_MS": "Clicks: start after the landing",
    "TRANSMUTE_HOLD_CLICKS_WINDOW_MS": "Clicks: end after the landing",
    "TRANSMUTE_HOLD_CLICKS_PRESS_MS": "Clicks: press time",
    "TRANSMUTE_HOLD_CLICKS_GAP_MS": "Clicks: gap",
    "TRANSMUTE_HOLD_CLICKS_RESERVE_MS": "Clicks: free time before the next pulse",
    "TRANSMUTE_HOLD_CLICKS_STYLE": "Clicks: taps or one hold",
    "TRANSMUTE_HOLD_CLICKS_GATE": "Clicks: only on marked rocks",
    # prestige, selling
    "PRESTIGE_HOLD_XP_FRACTION": "Wait for the next level from",
    "SELL_MODE": "Which ores to sell",
    "SELL_BAR_TARGETS": "Bars to keep before selling",
    # tuning, operation
    "OVERLAY_GUARD": "Clear what covers the game",
    "AUTO_RESUME_PAUSE_MIN": "Auto-resume after a pause",
    "FLOOR_PANEL_READ": "Open Floor Select to read the deepest floor",
    "FLOOR_AUTO_GUARD": "Keep floor Auto on",
    "FLOOR_AUTO_GUARD_REQUEST": "Floor Auto: ask for a floor check first",
    "FLOOR_AUTO_CHECK_INTERVAL_S": "Time between floor Auto checks",
    # star_stream, buff_zone, resource_panel
    "STAR_CATCH_LEAD_MS": "Star catch lead",
    "BUFF_ZONE_MODE": "React to buffs",
    "RESOURCE_PANEL_LOG": "Log the resource panel",
    "RESOURCE_PANEL_INTERVAL_S": "Time between panel reads",
    "TRANSMUTE_STATS": "Count pulses that mark the rocks",
}

SECTIONS = {
    "startup_defaults": ("At startup", "What is on when the bot starts, and which cards the dashboard shows."),
    "tapping": ("Taps", "How long the bot presses and how exactly it hits. Most presses stay near the tap press time. "
                "A press length set in a workflow step stays exact, unless it is below what the way of sending "
                "taps needs: 100 ms over adb, 20 ms over gRPC."),
    "adb": ("Device", "The emulator the bot plays on. When the main device does not answer, the bot tries "
            "the fallback ports."),
    "workflows": ("Workflows", "What applies to every workflow. The workflows themselves are under More, Workflow "
                  "editor. A timer or a workflow can have its own variation and log."),
    "freebies": ("Freebies", "The bot opens the Store when the green gauge on the shop button is high enough, and every "
                 "3 hours in any case. It finds the Freebie Pack, claims every banked pack and checks that the "
                 "banked count went down."),
    "founders": ("Founders Bundle", "The bot claims a Founders crate when it sees one, then asks for a bomb rotation. "
                 "Only switch the workflow on if you own the Founders Bundle."),
    "lootbug": ("Lootbug", "The bot taps a Lootbug and buys what is checked in its popup; it checks that the Buy box "
                "is gone afterwards. The game must have <b>Remove lootbug gem confirmation</b> on, so that one "
                "tap buys. The rewards to check are under Lootbug rewards."),
    "notices": ("Notices", "The bot saves a picture of a game notice, dismisses it with one tap and looks again. It never "
                "taps an unchanged notice twice. The pictures stay under More, Notices, until you delete them."),
    "items": ("Items", ""),
    "emulator": ("Emulator restart", "Restarts BlueStacks and the game after a time or when it uses too much memory. "
                 "It waits for the current action, and switches itself off when a restart fails twice."),
    "detect_level": ("Level reading", "The bot reads the level from the top left of the mine every 5 seconds."),
    "detect_floor": ("Floor tracking", "The bot knows the floor from Floor Select, from its own floor taps and from a prestige. "
                     "In between it compares the colours of the mine with those it knows of each floor."),
    "running_detection": ("Game running", "The bot looks for a small picture in the corner of the screen to know that the "
                          "game is open."),
    "screenshot_capture": ("Screenshots", "How the bot takes its pictures of the screen. An incomplete picture is never used, "
                           "and an old one never stands in for a failed new one."),
    "screenshot_viewer": ("Game screen card", "The card under More, Diagnostics shows the newest of these files. It takes no "
                          "screenshot of its own, so the picture can be old while screenshots fail."),
    "scroll": ("Scrolling", "The game only scrolls when the finger stays down. A longer time is more like a drag; a "
               "short one is a flick, which the game ignores."),
    "flight_recorder": ("Incident recorder", "Keeps the last screenshots, taps and log lines in memory and writes them to a "
                        "bundle when a workflow aborts or you tap Save incident. The bundles are under More, "
                        "Diagnostics."),
    "stuck_guard": ("Stuck guard", "Looks for repeated taps, repeated steps and unknown screens. <b>observe</b> logs it "
                    "and saves an incident, at most once in 10 minutes for the same reason; <b>act</b> also stops the "
                    "running workflow and goes back to the mine."),
}
