from pathlib import Path

MAIN_PATH = 'plugins/ARCPrison'

DEFAULT_CN = {
    "PLAYER_ONLY_COMMAND": "§c该指令只能由玩家执行",
    "NO_PERMISSION": "§c你没有权限执行此操作",
    "SETPRISONPOS_USAGE": "§e用法: /setprisonpos [prison|release]",
    "PRISON_POSITION_SET": "§a已设置监狱位置: {0}, {1}, {2} ({3})",
    "PRISON_POSITION_SET_FAILED": "§c设置监狱位置失败",
    "SET_PRISON_FIRST": "§c请先使用 /setprisonpos prison 设置监狱位置",
    "RELEASE_POSITION_SET": "§a已设置出狱位置: {0}, {1}, {2} ({3})",
    "RELEASE_POSITION_SET_FAILED": "§c设置出狱位置失败",
    "JAIL_USAGE": "§e用法: /jail <玩家名> [时长分钟|-1/无期] [原因]  §7不填时长则使用一键入狱默认刑期",
    "TIME_MUST_POSITIVE": "§c时长必须是正整数分钟，或 -1/无期",
    "NO_REASON_SPECIFIED": "未指定原因",
    "PRISON_NOT_SET": "§c尚未设置监狱位置，请先 /setprisonpos prison",
    "JAIL_SUCCESS": "§a已将玩家 §7{0} §a关入监狱 §7{1} §a分钟",
    "JAIL_SUCCESS_LIFE": "§a已将玩家 §7{0} §a判处无期徒刑",
    "JAIL_REASON": "§7原因: {0}",
    "JAIL_BROADCAST": "§c玩家 §7{0} §c因 §7{1} §c被关入监狱 §7{2} §c分钟",
    "JAIL_BROADCAST_LIFE": "§c玩家 §7{0} §c因 §7{1} §c被判处无期徒刑",
    "JAIL_FAILED": "§c关押玩家 {0} 失败（可能已在监狱、找不到玩家或监狱未设置）",
    "PLAYER_NOT_FOUND": "§c找不到玩家 {0}",
    "PLAYER_ALREADY_JAILED": "§c玩家 {0} 已经在监狱中",
    "PRISON_PANEL_TITLE": "§6监狱管理系统",
    "PRISON_PANEL_HEADER": "§6当前在押人员:",
    "PRISON_PANEL_NO_PRISONERS": "§a当前没有玩家在监狱中",
    "PRISON_PANEL_PRISONER_INFO": "§e{0} §7| 剩余: {1} §7| 原因: {2}",
    "PRISON_PANEL_LIFE_SENTENCE": "无期徒刑",
    "PRISON_PANEL_EXPIRED": "已到期",
    "PRISON_PANEL_TIME_HOURS_MINUTES": "{0}小时{1}分钟",
    "PRISON_PANEL_TIME_MINUTES": "{0}分钟",
    "PRISON_PANEL_JAIL_BUTTON": "§c关押玩家",
    "PRISON_PANEL_RELEASE_BUTTON": "§a释放玩家",
    "PRISON_PANEL_CLOSE_BUTTON": "§7关闭",
    "PRISON_PANEL_ERROR": "§c监狱面板出错",
    "JAIL_SELECT_PANEL_TITLE": "§6选择要关押的玩家",
    "JAIL_SELECT_NO_PLAYERS": "§c当前没有可关押的在线玩家",
    "JAIL_SELECT_CONTENT": "§f点击一名在线玩家将其关入监狱",
    "JAIL_SELECT_BACK_BUTTON": "§7返回",
    "JAIL_INPUT_PANEL_TITLE": "§6填写刑期",
    "JAIL_INPUT_INFO_LABEL": "§f目标玩家: §e{0}",
    "JAIL_INPUT_DURATION_LABEL": "§e时长（分钟，-1=无期）",
    "JAIL_INPUT_DURATION_PLACEHOLDER": "例如 30，或 -1",
    "JAIL_INPUT_REASON_LABEL": "§e入狱原因",
    "JAIL_INPUT_REASON_PLACEHOLDER": "可留空",
    "JAIL_INPUT_INVALID_DURATION": "§c时长无效，请输入正整数或 -1/无期",
    "JAIL_INPUT_SUCCESS": "§a已关押 {0} {1} 分钟，原因: {2}",
    "JAIL_INPUT_SUCCESS_LIFE": "§a已将 {0} 判处无期徒刑，原因: {1}",
    "JAIL_INPUT_FAILED": "§c关押 {0} 失败",
    "JAIL_RESULT_PANEL_TITLE": "§6关押结果",
    "RELEASE_SELECT_PANEL_TITLE": "§6选择要释放的玩家",
    "RELEASE_SELECT_NO_PRISONERS": "§a当前没有在押玩家",
    "RELEASE_SELECT_CONTENT": "§f点击一名在押玩家将其释放",
    "RELEASE_SELECT_BACK_BUTTON": "§7返回",
    "RELEASE_CONFIRM_PANEL_TITLE": "§6确认释放",
    "RELEASE_CONFIRM_INFO": "§f确认释放玩家 §e{0} §f？",
    "RELEASE_CONFIRM_BUTTON": "§a确认释放",
    "RELEASE_CANCEL_BUTTON": "§c取消",
    "RELEASE_SUCCESS": "§a已释放玩家 §c{0}",
    "RELEASE_FAILED": "§c释放玩家 {0} 失败",
    "RELEASE_BROADCAST": "§a玩家 §7{0} §a已出狱",
    "PLAYER_RELEASED": "§a你已被释放",
    "UNKNOWN_REASON": "未知原因",
    "JAILED_MESSAGE": "§c你已被关入监狱，原因: {0}",
    "RELEASED_TELEPORTED": "§a你已被传送到出狱点",
    "NEW_PLAYER_DEFAULT_REASON": "请阅读游戏守则，等待管理员审核放行",
    "NEW_PLAYER_JAILED_BROADCAST": "§e新玩家 §7{0} §e已被自动关入监狱 {1} 分钟",
    "NEW_PLAYER_JAILED_BROADCAST_LIFE": "§e新玩家 §7{0} §e已被自动关入监狱（无期徒刑，待审核）",
    "PRISONER_CANNOT_BREAK_BLOCKS": "§c坐牢期间不能破坏方块",
    "PRISONER_CANNOT_PLACE_BLOCKS": "§c坐牢期间不能放置方块",
    "PRISONER_CANNOT_INTERACT": "§c坐牢期间不能交互",
    "PRISONER_CANNOT_USE_COMMANDS": "§c坐牢期间不能使用指令",
    "PRISONER_CANNOT_CHANGE_GAMEMODE": "§c坐牢期间不能切换游戏模式",
    "PRISONER_TELEPORTED_BACK_DIMENSION": "§c禁止逃离监狱维度，已传送回去",
    "PRISONER_TELEPORTED_BACK_DISTANCE": "§c禁止远离监狱（距离 {0} 格），已传送回去",
}


class LanguageManager:
    language_dict = {}  # Class variable shared across instances

    def __init__(self, default_language_code):
        self.language_code = default_language_code.upper()
        if self.language_code not in LanguageManager.language_dict:
            LanguageManager.language_dict[self.language_code] = {}

        self.language_file_path = Path(MAIN_PATH) / f"{self.language_code}.txt"
        self._load_language_file()
        self._seed_defaults()

    def _load_language_file(self):
        self.language_file_path.parent.mkdir(exist_ok=True)

        if not self.language_file_path.exists():
            self.language_file_path.touch()

        with self.language_file_path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and "=" in line:
                    key, value = line.split("=", 1)
                    LanguageManager.language_dict[self.language_code][key.strip()] = value.strip()

    def _seed_defaults(self):
        """Fill missing/empty Chinese keys so a first install is usable."""
        if self.language_code != "CN":
            return
        table = LanguageManager.language_dict[self.language_code]
        missing = {
            key: value
            for key, value in DEFAULT_CN.items()
            if not str(table.get(key) or "").strip()
        }
        if not missing:
            return
        table.update(missing)
        with self.language_file_path.open("w", encoding="utf-8") as f:
            for key, value in table.items():
                f.write(f"{key}={value}\n")

    def GetText(self, key, lang_code=None):
        target_lang = (lang_code or self.language_code).upper()

        if target_lang not in LanguageManager.language_dict:
            LanguageManager(target_lang)

        table = LanguageManager.language_dict[target_lang]
        current = str(table.get(key) or "").strip()
        if current:
            return current

        default = DEFAULT_CN.get(key, "")
        target_file_path = Path(MAIN_PATH) / f"{target_lang}.txt"
        target_file_path.parent.mkdir(exist_ok=True)
        if key not in table:
            with target_file_path.open("a", encoding="utf-8") as f:
                f.write(f"\n{key}={default}")
        table[key] = default
        if not default:
            print(f'[ARCPrison] Key {key} not found in language file {target_lang}.txt.')
        return default
