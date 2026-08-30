import datetime
import os
import json
from pathlib import Path
from typing import Callable, Optional

from endstone import Player
from endstone.command import Command, CommandSender
from endstone.event import (
    event_handler,
    BlockBreakEvent,
    BlockPlaceEvent,
    PlayerInteractEvent,
    PlayerCommandEvent,
    PlayerJoinEvent,
)
from endstone.plugin import Plugin
from endstone.form import ActionForm, ModalForm, Label, TextInput

from .DatabaseManager import DatabaseManager
from .LanguageManager import LanguageManager
from .SettingManager import SettingManager


class ARCPrisonPlugin(Plugin):
    prefix = "ARCPrisonPlugin"
    api_version = "0.10"
    load = "POSTWORLD"

    # 无期徒刑标记：sentence_duration = -1
    LIFE_SENTENCE_DURATION = -1
    LIFE_SENTENCE_END_TIME = "9999-12-31 23:59:59"
    LIFE_DURATION_ALIASES = {"-1", "life", "forever", "permanent", "无期", "无限", "无期徒刑"}

    commands = {
        "prison": {
            "description": "Main command for the plugin",
            "usages": ["/prison"],
            "permissions": ["arc_prison.command.prison"],
        },
        "setprisonpos": {
            "description": "Set prison position and dimension, op only.",
            "usages": ["/setprisonpos [prison|release]"]
        },
        "jail": {
            "description": "One-click jail. Duration optional (minutes or -1/life). OP only.",
            "usages": ["/jail <PlayerName: string> [Duration: string] [Reason: string]"]
        }
    }

    permissions = {
        "python_example.prison": {
            "description": "Allow all users to use.",
            "default": False
        }
    }

    def _safe_log(self, level: str, message: str):
        """
        安全的日志记录方法，在logger未初始化时使用print
        :param level: 日志级别 (info, warning, error)
        :param message: 日志消息
        """
        if hasattr(self, 'logger') and self.logger is not None:
            if level.lower() == 'info':
                self.logger.info(message)
            elif level.lower() == 'warning':
                self.logger.warning(message)
            elif level.lower() == 'error':
                self.logger.error(message)
            else:
                self.logger.info(message)
        else:
            # 如果logger未初始化，使用print
            print(f"[{level.upper()}] {message}")

    def _resolve_online_player(self, xuid: str = "", name: str = "") -> Optional[Player]:
        """从 online_players 重取活对象，避免对已销毁 Player 调用方法导致 purecall 崩服。"""
        xuid_s = str(xuid or "").strip()
        if xuid_s:
            for p in self.server.online_players:
                if str(getattr(p, "xuid", "") or "").strip() == xuid_s:
                    return p
        name_s = str(name or "").strip()
        if name_s:
            try:
                return self.server.get_player(name_s)
            except Exception:
                return None
        return None

    def run_player_task(self, player: Player, fn: Callable[[Player], None], delay: int = 0):
        """调度仅对仍在线玩家执行的回调；闭包只存 xuid/name。"""
        xuid = str(getattr(player, "xuid", "") or "").strip()
        name = str(getattr(player, "name", "") or "").strip()

        def _wrapped() -> None:
            p = self._resolve_online_player(xuid, name)
            if p is None:
                return
            fn(p)

        return self.server.scheduler.run_task(self, _wrapped, delay=delay)

    def on_load(self) -> None:
        self._safe_log('info', "[ARCPrison]on_load is called!")
        
        # 初始化语言管理器
        self.language_manager = LanguageManager("CN")

        # 初始化配置（新玩家默认坐牢等）
        self._init_settings()
        
        # 初始化数据库管理器
        db_path = os.path.join("plugins", "ARCPrison", "prison.db")
        self.db_manager = DatabaseManager(db_path)
        
        # 创建监狱位置表
        self._create_prison_table()

    def on_enable(self) -> None:
        self._safe_log('info', "[ARCPrison]on_enable is called!")
        self.register_events(self)
        
        # 启动10秒定时器检查监狱状态
        self._start_prison_monitor_timer()

    def on_disable(self) -> None:
        self._safe_log('info', "on_disable is called!")
        
        # 取消监控定时器
        if hasattr(self, 'monitor_task') and self.monitor_task:
            self.monitor_task.cancel()
            self._safe_log('info', "[ARCPrison] Prison monitor timer cancelled")
        
        # 关闭数据库连接
        if hasattr(self, 'db_manager'):
            self.db_manager.close()
    
    def on_command(self, sender: CommandSender, command: Command, args: list[str]) -> bool:
        match command.name:
            case "prison":
                if hasattr(sender, 'location') and hasattr(sender, 'send_form'):
                    self._show_prison_panel(sender)
                else:
                    sender.send_message(self.language_manager.GetText("PLAYER_ONLY_COMMAND"))
            case "setprisonpos":
                return self._handle_set_prison_pos(sender, args)
            case "jail":
                return self._handle_jail_command(sender, args)
        return True
    
    # 数据库
    def _create_prison_table(self) -> None:
        """创建监狱相关数据表"""
        # 创建监狱位置表
        position_fields = {
            "id": "INTEGER PRIMARY KEY AUTOINCREMENT",
            "prison_x": "REAL NOT NULL",
            "prison_y": "REAL NOT NULL", 
            "prison_z": "REAL NOT NULL",
            "prison_dimension": "TEXT NOT NULL",
            "release_x": "REAL",
            "release_y": "REAL",
            "release_z": "REAL", 
            "release_dimension": "TEXT",
            "set_by": "TEXT NOT NULL",
            "set_time": "TEXT NOT NULL"
        }
        
        if self.db_manager.create_table("prison_positions", position_fields):
            self._safe_log('info', "[ARCPrison] Prison positions table created successfully")
        else:
            self._safe_log('error', "[ARCPrison] Failed to create prison positions table")
        
        # 创建坐牢玩家表
        prisoner_fields = {
            "id": "INTEGER PRIMARY KEY AUTOINCREMENT",
            "player_name": "TEXT NOT NULL UNIQUE",
            "player_uuid": "TEXT NOT NULL",
            "prison_time": "TEXT NOT NULL",  # 入狱时间
            "sentence_duration": "INTEGER NOT NULL",  # 坐牢期限（分钟），-1 表示无期徒刑
            "sentence_end_time": "TEXT NOT NULL",  # 刑期结束时间
            "reason": "TEXT NOT NULL",  # 入狱原因
            "jailed_by": "TEXT NOT NULL",  # 执行者
            "previous_permission": "TEXT",  # 入狱前的 Bedrock 权限等级
            "player_xuid": "TEXT",  # 入狱时 xuid，离线释放时写回 permissions.json
            "is_active": "INTEGER NOT NULL DEFAULT 1"  # 是否处于服刑状态 (0: 已释放, 1: 服刑中)
        }
        
        if self.db_manager.create_table("prisoners", prisoner_fields):
            self._safe_log('info', "[ARCPrison] Prisoners table created successfully")
        else:
            self._safe_log('error', "[ARCPrison] Failed to create prisoners table")

        self._ensure_column("prisoners", "previous_permission", "TEXT")
        self._ensure_column("prisoners", "player_xuid", "TEXT")

        # 已知玩家表（用于判断是否为新玩家）
        known_player_fields = {
            "id": "INTEGER PRIMARY KEY AUTOINCREMENT",
            "player_name": "TEXT NOT NULL",
            "player_uuid": "TEXT NOT NULL UNIQUE",
            "first_join_time": "TEXT NOT NULL"
        }
        if self.db_manager.create_table("known_players", known_player_fields):
            self._safe_log('info', "[ARCPrison] Known players table created successfully")
        else:
            self._safe_log('error', "[ARCPrison] Failed to create known players table")

    def _init_settings(self) -> None:
        """初始化默认配置项"""
        self.setting_manager = SettingManager()
        defaults = {
            # 新玩家自动入狱默认关闭，避免玩家刚进服就被关入监狱
            "NEW_PLAYER_AUTO_JAIL": "false",
            "NEW_PLAYER_JAIL_DURATION": "-1",
            "NEW_PLAYER_JAIL_REASON": "请阅读游戏守则，等待管理员审核放行",
            "QUICK_JAIL_DURATION": "30",
            "QUICK_JAIL_REASON": "弧光天星一键入狱",
        }
        for key, default_value in defaults.items():
            current = SettingManager.setting_dict.get(key)
            if not current:
                self.setting_manager.SetSetting(key, default_value)

    def _ensure_column(self, table: str, column: str, definition: str) -> None:
        """为已有表补充缺失字段"""
        try:
            columns = self.db_manager.query_all(f"PRAGMA table_info({table})")
            existing = {col["name"] for col in columns}
            if column not in existing:
                self.db_manager.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                self._safe_log('info', f"[ARCPrison] Added column {column} to {table}")
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Ensure column error: {str(e)}")

    def _is_setting_enabled(self, key: str) -> bool:
        value = self.setting_manager.GetSetting(key)
        return value is not None and value.lower() in ("true", "1", "yes", "on")

    def _is_life_sentence(self, duration_minutes: int) -> bool:
        return duration_minutes == self.LIFE_SENTENCE_DURATION

    def _parse_jail_duration(self, value) -> int | None:
        """解析坐牢时长，返回分钟数；-1 为无期徒刑；无效返回 None"""
        if value is None:
            return None
        text = str(value).strip().lower()
        if text in self.LIFE_DURATION_ALIASES:
            return self.LIFE_SENTENCE_DURATION
        try:
            minutes = int(text)
            if minutes == self.LIFE_SENTENCE_DURATION or minutes > 0:
                return minutes
        except (TypeError, ValueError):
            pass
        return None

    def _format_remaining_text(self, prisoner_data: dict) -> str:
        """格式化剩余刑期显示文本"""
        if self._is_life_sentence(prisoner_data.get("sentence_duration", 0)):
            return self.language_manager.GetText("PRISON_PANEL_LIFE_SENTENCE")

        end_time = datetime.datetime.strptime(prisoner_data["sentence_end_time"], "%Y-%m-%d %H:%M:%S")
        remaining_minutes = int((end_time - datetime.datetime.now()).total_seconds() / 60)
        if remaining_minutes <= 0:
            return self.language_manager.GetText("PRISON_PANEL_EXPIRED")

        hours = remaining_minutes // 60
        minutes = remaining_minutes % 60
        if hours > 0:
            return self.language_manager.GetText("PRISON_PANEL_TIME_HOURS_MINUTES").format(hours, minutes)
        return self.language_manager.GetText("PRISON_PANEL_TIME_MINUTES").format(minutes)

    def _is_known_player(self, player_uuid: str) -> bool:
        record = self.db_manager.query_one(
            "SELECT id FROM known_players WHERE player_uuid = ?",
            (player_uuid,)
        )
        return record is not None

    def _mark_player_known(self, player) -> None:
        player_uuid = str(player.unique_id)
        if self._is_known_player(player_uuid):
            return
        self.db_manager.insert("known_players", {
            "player_name": player.name,
            "player_uuid": player_uuid,
            "first_join_time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })

    def _get_player_bedrock_permission(self, player) -> str:
        """读取玩家当前 Bedrock 权限等级，默认 member"""
        xuid = getattr(player, "xuid", None)
        if not xuid:
            return "member"
        try:
            permissions_path = Path("permissions.json")
            if not permissions_path.exists():
                return "member"
            with permissions_path.open("r", encoding="utf-8") as f:
                content = f.read().strip()
                if not content:
                    return "member"
                permissions = json.loads(content)
            for entry in permissions:
                if str(entry.get("xuid")) == str(xuid):
                    return entry.get("permission", "member")
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Get bedrock permission error: {str(e)}")
        return "member"

    def _normalize_restore_permission(self, previous_permission: str | None) -> str:
        """释放后至少恢复为 member，避免仍停留在 visitor"""
        restore_level = previous_permission if previous_permission in ("visitor", "member", "operator") else "member"
        if restore_level == "visitor":
            return "member"
        return restore_level

    def _set_bedrock_permission_by_xuid(self, xuid: str, permission_level: str, player_name: str = "") -> bool:
        """通过 xuid 写 permissions.json（玩家可离线）"""
        try:
            if not xuid:
                self._safe_log('warning', f"[ARCPrison] Empty xuid for {player_name or 'unknown'}, skip permission change")
                return False

            permissions_path = Path("permissions.json")
            permissions = []
            if permissions_path.exists():
                with permissions_path.open("r", encoding="utf-8") as f:
                    content = f.read().strip()
                    if content:
                        permissions = json.loads(content)

            found = False
            for entry in permissions:
                if str(entry.get("xuid")) == str(xuid):
                    entry["permission"] = permission_level
                    found = True
                    break
            if not found:
                permissions.append({"permission": permission_level, "xuid": str(xuid)})

            with permissions_path.open("w", encoding="utf-8") as f:
                json.dump(permissions, f, indent=4)

            self.server.dispatch_command(self.server.command_sender, "permission reload")
            label = player_name or str(xuid)
            self._safe_log('info', f"[ARCPrison] Set {label} permission to {permission_level}")
            return True
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Set bedrock permission error: {str(e)}")
            return False

    def _set_player_bedrock_permission(self, player, permission_level: str) -> bool:
        """通过 permissions.json 设置在线玩家的 Bedrock 权限（visitor/member/operator）"""
        xuid = getattr(player, "xuid", None)
        if not xuid:
            self._safe_log('warning', f"[ARCPrison] No xuid for {player.name}, skip permission change")
            return False
        return self._set_bedrock_permission_by_xuid(str(xuid), permission_level, player.name)

    def _apply_prisoner_restrictions(self, player) -> None:
        """对坐牢玩家施加游客权限（不改游戏模式；破坏/交互由事件拦截）"""
        self._set_player_bedrock_permission(player, "visitor")

    def _remove_prisoner_restrictions(
        self,
        previous_permission: str = "member",
        player=None,
        player_xuid: str | None = None,
        player_name: str = "",
    ) -> None:
        """释放时恢复原权限（在线/离线均可，不改游戏模式）"""
        restore_level = self._normalize_restore_permission(previous_permission)
        if player is not None:
            self._set_player_bedrock_permission(player, restore_level)
            return
        xuid = str(player_xuid or "").strip()
        if xuid:
            self._set_bedrock_permission_by_xuid(xuid, restore_level, player_name)

    def _restore_stale_visitor_if_needed(self, player) -> None:
        """兼容旧版：离线出狱后仍卡在 visitor 的玩家，进服时补恢复"""
        try:
            if self._get_player_bedrock_permission(player) != "visitor":
                return
            self._set_player_bedrock_permission(player, "member")
            self._safe_log('info', f"[ARCPrison] Restored stale visitor permission for {player.name}")
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Restore stale visitor error: {str(e)}")

    def _handle_player_join_delayed(self, player: Player) -> None:
        """玩家加入后的延迟处理：新玩家入狱 / 在押玩家重新施加限制"""
        try:
            player_name = player.name

            if self.api_is_player_imprisoned(player_name):
                self._apply_prisoner_restrictions(player)
                self._teleport_player_to_prison(player_name)
                self._mark_player_known(player)
                return

            # 已释放但仍可能残留 visitor（尤其是离线出狱）
            self._restore_stale_visitor_if_needed(player)

            if player.is_op:
                self._mark_player_known(player)
                return

            player_uuid = str(player.unique_id)
            is_new = not self._is_known_player(player_uuid)
            if not is_new:
                return

            # 未开启新玩家默认坐牢时，仅登记为已知玩家
            if not self._is_setting_enabled("NEW_PLAYER_AUTO_JAIL"):
                self._mark_player_known(player)
                return

            prison_pos = self.db_manager.query_one("SELECT * FROM prison_positions ORDER BY id DESC LIMIT 1")
            if not prison_pos:
                # 监狱未设置时不登记，待设置后下次进服再自动入狱
                self._safe_log('warning', "[ARCPrison] New player auto jail skipped: prison position not set")
                return

            duration = self._parse_jail_duration(
                self.setting_manager.GetSetting("NEW_PLAYER_JAIL_DURATION")
            )
            if duration is None:
                duration = self.LIFE_SENTENCE_DURATION

            reason = self.setting_manager.GetSetting("NEW_PLAYER_JAIL_REASON")
            if not reason:
                reason = self.language_manager.GetText("NEW_PLAYER_DEFAULT_REASON")

            if self.api_jail_player(player_name, duration, reason, "System"):
                self._mark_player_known(player)
                if self._is_life_sentence(duration):
                    self.server.broadcast_message(
                        self.language_manager.GetText("NEW_PLAYER_JAILED_BROADCAST_LIFE").format(player.name)
                    )
                else:
                    self.server.broadcast_message(
                        self.language_manager.GetText("NEW_PLAYER_JAILED_BROADCAST").format(player.name, duration)
                    )
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Handle player join error: {str(e)}")

    # 事件监听器 - 拦截坐牢玩家的操作
    @event_handler
    def on_block_break(self, event: BlockBreakEvent):
        """拦截坐牢玩家的方块破坏"""
        if event.player.is_op:
            return
        
        if self.api_is_player_imprisoned(event.player.name):
            event.is_cancelled = True
            event.player.send_message(self.language_manager.GetText("PRISONER_CANNOT_BREAK_BLOCKS"))
            self._safe_log('info', f"[ARCPrison] Prevented imprisoned player {event.player.name} from breaking blocks")
    
    @event_handler  
    def on_block_place(self, event: BlockPlaceEvent):
        """拦截坐牢玩家的方块放置"""
        if event.player.is_op:
            return
            
        if self.api_is_player_imprisoned(event.player.name):
            event.is_cancelled = True
            event.player.send_message(self.language_manager.GetText("PRISONER_CANNOT_PLACE_BLOCKS"))
            self._safe_log('info', f"[ARCPrison] Prevented imprisoned player {event.player.name} from placing blocks")
    
    @event_handler
    def on_player_interact(self, event: PlayerInteractEvent):
        """拦截坐牢玩家的交互操作"""
        if event.player.is_op:
            return
            
        if self.api_is_player_imprisoned(event.player.name):
            event.is_cancelled = True
            event.player.send_message(self.language_manager.GetText("PRISONER_CANNOT_INTERACT"))
            self._safe_log('info', f"[ARCPrison] Prevented imprisoned player {event.player.name} from interacting")
    
    @event_handler
    def on_player_command(self, event: PlayerCommandEvent):
        """拦截坐牢玩家的命令执行"""
        if event.player.is_op:
            return
            
        if self.api_is_player_imprisoned(event.player.name):
            event.is_cancelled = True
            event.player.send_message(self.language_manager.GetText("PRISONER_CANNOT_USE_COMMANDS"))
            self._safe_log('info', f"[ARCPrison] Prevented imprisoned player {event.player.name} from using command: {event.command}")

    @event_handler
    def on_player_join(self, event: PlayerJoinEvent):
        """玩家加入：新玩家默认入狱，在押玩家重新施加限制"""
        try:
            self.run_player_task(event.player, self._handle_player_join_delayed, delay=20)
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Schedule join handler error: {str(e)}")
            self._handle_player_join_delayed(event.player)

    # 主要功能
    # 监狱监控系统
    def _start_prison_monitor_timer(self):
        """启动监狱监控定时器"""
        try:
            # 使用服务器调度器每10秒执行一次检查
            self.monitor_task = self.server.scheduler.run_task(
                plugin=self,
                task=self._prison_monitor_callback,
                delay=0,        # 立即开始
                period=200      # 每200 ticks (10秒) 重复执行
            )
            self._safe_log('info', "[ARCPrison] Prison monitor timer started (10 second interval)")
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Failed to start prison monitor timer: {str(e)}")
    
    def _prison_monitor_callback(self):
        """监狱监控定时器回调"""
        try:
            # 获取所有在监狱的玩家
            imprisoned_players = self.db_manager.query_all(
                "SELECT * FROM prisoners WHERE is_active = 1"
            )
            
            if not imprisoned_players:
                return
            
            # 获取监狱位置
            prison_pos = self.db_manager.query_one("SELECT * FROM prison_positions ORDER BY id DESC LIMIT 1")
            if not prison_pos:
                return
            
            current_time = datetime.datetime.now()
            
            for prisoner in imprisoned_players:
                player_name = prisoner['player_name']
                
                # 无期徒刑不自动释放
                if not self._is_life_sentence(prisoner['sentence_duration']):
                    end_time = datetime.datetime.strptime(prisoner['sentence_end_time'], "%Y-%m-%d %H:%M:%S")
                    if current_time >= end_time:
                        self._release_player(player_name)
                        continue
                
                # 检查玩家是否在线且距离监狱位置
                self._check_prisoner_location(player_name, prison_pos)
                    
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Prison monitor callback error: {str(e)}")
    
    def _check_prisoner_location(self, player_name: str, prison_pos):
        """检查坐牢玩家的位置，如果距离监狱太远则传送回去"""
        try:
            player = self._resolve_online_player(name=player_name)
            if player is None:
                return

            player_loc = player.location
            
            # 检查是否在同一维度
            if player_loc.dimension.name != prison_pos['prison_dimension']:
                # 不在同一维度，传送回监狱
                self._teleport_player_to_prison(player_name)
                player.send_message(self.language_manager.GetText("PRISONER_TELEPORTED_BACK_DIMENSION"))
                self._safe_log('info', f"[ARCPrison] Teleported {player_name} back to prison (wrong dimension)")
                return
            
            # 计算曼哈顿距离
            prison_x, prison_y, prison_z = prison_pos['prison_x'], prison_pos['prison_y'], prison_pos['prison_z']
            distance = self._calculate_manhattan_distance(
                (player_loc.x, player_loc.y, player_loc.z),
                (prison_x, prison_y, prison_z)
            )
            
            # 如果距离大于20，传送回监狱
            if distance > 20:
                self._teleport_player_to_prison(player_name)
                player.send_message(self.language_manager.GetText("PRISONER_TELEPORTED_BACK_DISTANCE").format(int(distance)))
                self._safe_log('info', f"[ARCPrison] Teleported {player_name} back to prison (distance: {distance:.1f})")
                
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Check prisoner location error: {str(e)}")
    
    def _handle_set_prison_pos(self, sender: CommandSender, args: list[str]) -> bool:
        """处理设置监狱位置命令"""
        # 检查是否为玩家
        if not (hasattr(sender, 'location') and hasattr(sender, 'is_op')):
            sender.send_message(self.language_manager.GetText("PLAYER_ONLY_COMMAND"))
            return True
            
        # 检查是否为OP
        if not sender.is_op:
            sender.send_message(self.language_manager.GetText("NO_PERMISSION"))
            return True
        
        # 确定设置类型（监狱位置 或 出狱位置）
        pos_type = "prison"  # 默认设置监狱位置
        if args and len(args) > 0:
            if args[0].lower() in ["release", "出狱"]:
                pos_type = "release"
            elif args[0].lower() in ["prison", "监狱"]:
                pos_type = "prison"
            else:
                sender.send_message(self.language_manager.GetText("SETPRISONPOS_USAGE"))
                return True
            
        player = sender
        location = player.location
        
        # 获取当前位置和维度信息
        x = location.x
        y = location.y
        z = location.z
        dimension = location.dimension.name
        player_name = player.name
        current_time = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        # 获取现有的监狱配置
        existing_prison = self.db_manager.query_one("SELECT * FROM prison_positions ORDER BY id DESC LIMIT 1")
        
        if pos_type == "prison":
            # 设置监狱位置
            data = {
                "prison_x": x,
                "prison_y": y,
                "prison_z": z,
                "prison_dimension": dimension,
                "release_x": existing_prison.get("release_x") if existing_prison else None,
                "release_y": existing_prison.get("release_y") if existing_prison else None,
                "release_z": existing_prison.get("release_z") if existing_prison else None,
                "release_dimension": existing_prison.get("release_dimension") if existing_prison else None,
                "set_by": player_name,
                "set_time": current_time
            }
            
            # 清除旧记录并插入新记录
            self.db_manager.execute("DELETE FROM prison_positions")
            
            if self.db_manager.insert("prison_positions", data):
                sender.send_message(self.language_manager.GetText("PRISON_POSITION_SET").format(x, y, z, dimension))
                self._safe_log('info', f"[ARCPrison] Prison position set by {player_name} at ({x:.2f}, {y:.2f}, {z:.2f}) in dimension {dimension}")
            else:
                sender.send_message(self.language_manager.GetText("PRISON_POSITION_SET_FAILED"))
                self._safe_log('error', "[ARCPrison] Failed to set prison position")
                
        else:
            # 设置出狱位置
            if not existing_prison:
                sender.send_message(self.language_manager.GetText("SET_PRISON_FIRST"))
                return True
                
            # 更新出狱位置
            success = self.db_manager.update(
                table='prison_positions',
                data={
                    'release_x': x,
                    'release_y': y,
                    'release_z': z,
                    'release_dimension': dimension
                },
                where='id = ?',
                params=(existing_prison['id'],)
            )
            
            if success:
                sender.send_message(self.language_manager.GetText("RELEASE_POSITION_SET").format(x, y, z, dimension))
                self._safe_log('info', f"[ARCPrison] Release position set by {player_name} at ({x:.2f}, {y:.2f}, {z:.2f}) in dimension {dimension}")
            else:
                sender.send_message(self.language_manager.GetText("RELEASE_POSITION_SET_FAILED"))
                self._safe_log('error', "[ARCPrison] Failed to set release position")
            
        return True
    
    def _default_quick_jail_duration(self) -> int:
        parsed = self._parse_jail_duration(self.setting_manager.GetSetting("QUICK_JAIL_DURATION"))
        return parsed if parsed is not None else 30

    def _default_quick_jail_reason(self) -> str:
        reason = str(self.setting_manager.GetSetting("QUICK_JAIL_REASON") or "").strip()
        return reason or self.language_manager.GetText("NO_REASON_SPECIFIED")

    def _resolve_player_name(self, player_name: str) -> str:
        name = str(player_name or "").strip()
        if not name:
            return ""
        online = self.server.get_player(name)
        if online is not None:
            return str(online.name)
        lowered = name.lower()
        partial = []
        for player in list(self.server.online_players or []):
            current = str(getattr(player, "name", "") or "")
            if not current:
                continue
            if current.lower() == lowered:
                return current
            if lowered in current.lower():
                partial.append(current)
        if len(partial) == 1:
            return partial[0]
        return name

    def _prison_position_ready(self) -> bool:
        return self.db_manager.query_one(
            "SELECT id FROM prison_positions ORDER BY id DESC LIMIT 1"
        ) is not None

    def _announce_jail(self, player_name: str, duration_minutes: int, reason: str) -> str:
        if self._is_life_sentence(duration_minutes):
            sender_text = (
                self.language_manager.GetText("JAIL_SUCCESS_LIFE").format(player_name)
                + "\n"
                + self.language_manager.GetText("JAIL_REASON").format(reason)
            )
            self.server.broadcast_message(
                self.language_manager.GetText("JAIL_BROADCAST_LIFE").format(player_name, reason)
            )
            return sender_text
        sender_text = (
            self.language_manager.GetText("JAIL_SUCCESS").format(player_name, duration_minutes)
            + "\n"
            + self.language_manager.GetText("JAIL_REASON").format(reason)
        )
        self.server.broadcast_message(
            self.language_manager.GetText("JAIL_BROADCAST").format(player_name, reason, duration_minutes)
        )
        return sender_text

    def _handle_jail_command(self, sender: CommandSender, args: list[str]) -> bool:
        """处理关入监狱命令；只填玩家名时走一键入狱默认刑期。"""
        if not sender.is_op:
            sender.send_message(self.language_manager.GetText("NO_PERMISSION"))
            return True

        if not args:
            sender.send_message(self.language_manager.GetText("JAIL_USAGE"))
            return True

        player_name = args[0]
        duration_minutes = None
        reason_parts = []
        if len(args) >= 2:
            parsed = self._parse_jail_duration(args[1])
            if parsed is not None:
                duration_minutes = parsed
                reason_parts = args[2:]
            else:
                reason_parts = args[1:]
        reason = " ".join(reason_parts).strip()
        executor_name = sender.name if hasattr(sender, "location") else "控制台"
        result = self.api_quick_jail(
            player_name,
            duration_minutes=duration_minutes,
            reason=reason,
            jailed_by=executor_name,
            announce=True,
        )
        sender.send_message(str(result.get("text") or result.get("error") or "关押失败"))
        return True

    # 监狱管理面板系统
    def _show_prison_panel(self, player):
        """显示监狱信息面板"""
        try:
            # 获取所有在监狱的玩家
            imprisoned_players = self.db_manager.query_all(
                "SELECT * FROM prisoners WHERE is_active = 1 ORDER BY sentence_end_time ASC"
            )
            
            # 构建显示内容
            if not imprisoned_players:
                content = self.language_manager.GetText("PRISON_PANEL_NO_PRISONERS")
            else:
                prisoner_list = []
                for prisoner in imprisoned_players:
                    prisoner_info = self.language_manager.GetText("PRISON_PANEL_PRISONER_INFO").format(
                        prisoner['player_name'],
                        self._format_remaining_text(prisoner),
                        prisoner['reason']
                    )
                    prisoner_list.append(prisoner_info)
                
                content = self.language_manager.GetText("PRISON_PANEL_HEADER") + "\n" + "\n".join(prisoner_list)
            
            # 创建面板
            prison_panel = ActionForm(
                title=self.language_manager.GetText("PRISON_PANEL_TITLE"),
                content=content
            )
            
            # 如果是OP，添加关押玩家按钮
            if player.is_op:
                prison_panel.add_button(
                    self.language_manager.GetText("PRISON_PANEL_JAIL_BUTTON"),
                    on_click=lambda sender: self._show_jail_player_select_panel(sender)
                )
                
                # 添加释放玩家按钮（只有存在在押犯人时才显示）
                if imprisoned_players:
                    prison_panel.add_button(
                        self.language_manager.GetText("PRISON_PANEL_RELEASE_BUTTON"),
                        on_click=lambda sender: self._show_release_player_select_panel(sender)
                    )
            
            # 添加关闭按钮
            prison_panel.add_button(
                self.language_manager.GetText("PRISON_PANEL_CLOSE_BUTTON"),
                on_click=lambda sender: None  # 关闭面板
            )
            
            player.send_form(prison_panel)
            
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Show prison panel error: {str(e)}")
            player.send_message(self.language_manager.GetText("PRISON_PANEL_ERROR"))
    
    def _show_jail_player_select_panel(self, player):
        """显示选择要关押的玩家面板"""
        try:
            online_players = self.server.online_players
            # 过滤掉自己和已经在监狱的玩家
            available_players = []
            for p in online_players:
                if p.name != player.name and not self.api_is_player_imprisoned(p.name):
                    available_players.append(p)
            
            if not available_players:
                # 没有可关押的玩家
                no_players_form = ActionForm(
                    title=self.language_manager.GetText("JAIL_SELECT_PANEL_TITLE"),
                    content=self.language_manager.GetText("JAIL_SELECT_NO_PLAYERS"),
                    on_close=lambda sender: self._show_prison_panel(sender)
                )
                player.send_form(no_players_form)
                return
            
            # 创建玩家选择面板
            player_select_panel = ActionForm(
                title=self.language_manager.GetText("JAIL_SELECT_PANEL_TITLE"),
                content=self.language_manager.GetText("JAIL_SELECT_CONTENT")
            )
            
            # 为每个可关押的玩家添加按钮
            for target_player in available_players:
                target_name = target_player.name
                player_select_panel.add_button(
                    target_name,
                    on_click=lambda sender, name=target_name: self._show_jail_input_panel(sender, name)
                )
            
            # 添加返回按钮
            player_select_panel.add_button(
                self.language_manager.GetText("JAIL_SELECT_BACK_BUTTON"),
                on_click=lambda sender: self._show_prison_panel(sender)
            )
            
            player.send_form(player_select_panel)
            
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Show jail player select panel error: {str(e)}")
            player.send_message(self.language_manager.GetText("PRISON_PANEL_ERROR"))
    
    def _show_jail_input_panel(self, player, target_name: str):
        """显示关押参数输入面板"""
        try:
            # 添加信息标签
            info_label = Label(
                text=self.language_manager.GetText("JAIL_INPUT_INFO_LABEL").format(target_name)
            )
            
            # 坐牢时长输入（-1 为无期徒刑）
            duration_input = TextInput(
                label=self.language_manager.GetText("JAIL_INPUT_DURATION_LABEL"),
                placeholder=self.language_manager.GetText("JAIL_INPUT_DURATION_PLACEHOLDER"),
                default_value="-1"
            )
            
            # 坐牢原因输入
            reason_input = TextInput(
                label=self.language_manager.GetText("JAIL_INPUT_REASON_LABEL"),
                placeholder=self.language_manager.GetText("JAIL_INPUT_REASON_PLACEHOLDER"),
                default_value=""
            )
            
            def try_jail_player(sender, json_str: str):
                try:
                    data = json.loads(json_str)
                    duration_str = data[1]  # 时长输入
                    reason = data[2] if data[2].strip() else self.language_manager.GetText("NO_REASON_SPECIFIED")  # 原因输入
                    
                    # 验证时长（支持 -1 / life / 无期 等无期徒刑写法）
                    duration_minutes = self._parse_jail_duration(duration_str)
                    if duration_minutes is None:
                        result_form = ActionForm(
                            title=self.language_manager.GetText("JAIL_RESULT_PANEL_TITLE"),
                            content=self.language_manager.GetText("JAIL_INPUT_INVALID_DURATION"),
                            on_close=lambda s, name=target_name: self._show_jail_input_panel(s, name)
                        )
                        sender.send_form(result_form)
                        return
                    
                    # 检查监狱是否已设置
                    prison_pos = self.db_manager.query_one("SELECT * FROM prison_positions ORDER BY id DESC LIMIT 1")
                    if not prison_pos:
                        result_form = ActionForm(
                            title=self.language_manager.GetText("JAIL_RESULT_PANEL_TITLE"),
                            content=self.language_manager.GetText("PRISON_NOT_SET"),
                            on_close=lambda s: self._show_prison_panel(s)
                        )
                        sender.send_form(result_form)
                        return
                    
                    # 执行关押
                    success = self.api_jail_player(target_name, duration_minutes, reason, sender.name)
                    
                    if success:
                        if self._is_life_sentence(duration_minutes):
                            result_content = self.language_manager.GetText("JAIL_INPUT_SUCCESS_LIFE").format(
                                target_name, reason
                            )
                            self.server.broadcast_message(
                                self.language_manager.GetText("JAIL_BROADCAST_LIFE").format(
                                    target_name, reason
                                )
                            )
                        else:
                            result_content = self.language_manager.GetText("JAIL_INPUT_SUCCESS").format(
                                target_name, duration_minutes, reason
                            )
                            self.server.broadcast_message(
                                self.language_manager.GetText("JAIL_BROADCAST").format(
                                    target_name, reason, duration_minutes
                                )
                            )
                    else:
                        result_content = self.language_manager.GetText("JAIL_INPUT_FAILED").format(target_name)
                    
                    result_form = ActionForm(
                        title=self.language_manager.GetText("JAIL_RESULT_PANEL_TITLE"),
                        content=result_content,
                        on_close=lambda s: self._show_prison_panel(s)
                    )
                    sender.send_form(result_form)
                    
                except Exception as e:
                    self._safe_log('error', f"[ARCPrison] Jail player form submit error: {str(e)}")
                    error_form = ActionForm(
                        title=self.language_manager.GetText("JAIL_RESULT_PANEL_TITLE"),
                        content=self.language_manager.GetText("PRISON_PANEL_ERROR"),
                        on_close=lambda s: self._show_prison_panel(s)
                    )
                    sender.send_form(error_form)
            
            jail_input_panel = ModalForm(
                title=self.language_manager.GetText("JAIL_INPUT_PANEL_TITLE"),
                controls=[info_label, duration_input, reason_input],
                on_close=lambda sender: self._show_jail_player_select_panel(sender),
                on_submit=try_jail_player
            )
            player.send_form(jail_input_panel)
            
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Show jail input panel error: {str(e)}")
            player.send_message(self.language_manager.GetText("PRISON_PANEL_ERROR"))
    
    def _show_release_player_select_panel(self, player):
        """显示选择要释放的玩家面板"""
        try:
            # 获取所有在监狱的玩家
            imprisoned_players = self.db_manager.query_all(
                "SELECT * FROM prisoners WHERE is_active = 1 ORDER BY sentence_end_time ASC"
            )
            
            if not imprisoned_players:
                # 没有在押犯人
                no_prisoners_form = ActionForm(
                    title=self.language_manager.GetText("RELEASE_SELECT_PANEL_TITLE"),
                    content=self.language_manager.GetText("RELEASE_SELECT_NO_PRISONERS"),
                    on_close=lambda sender: self._show_prison_panel(sender)
                )
                player.send_form(no_prisoners_form)
                return
            
            # 创建释放玩家选择面板
            release_select_panel = ActionForm(
                title=self.language_manager.GetText("RELEASE_SELECT_PANEL_TITLE"),
                content=self.language_manager.GetText("RELEASE_SELECT_CONTENT")
            )
            
            # 为每个在押犯人添加按钮
            for prisoner_data in imprisoned_players:
                player_name = prisoner_data['player_name']
                remaining_text = self._format_remaining_text(prisoner_data)
                button_text = f"{player_name} - {remaining_text}"
                
                release_select_panel.add_button(
                    button_text,
                    on_click=lambda sender, prisoner=prisoner_data, remaining=remaining_text: self._show_release_confirm_panel(sender, prisoner, remaining)
                )
            
            # 添加返回按钮
            release_select_panel.add_button(
                self.language_manager.GetText("RELEASE_SELECT_BACK_BUTTON"),
                on_click=lambda sender: self._show_prison_panel(sender)
            )
            
            player.send_form(release_select_panel)
            
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Show release player select panel error: {str(e)}")
            player.send_message(self.language_manager.GetText("PRISON_PANEL_ERROR"))
    
    def _show_release_confirm_panel(self, player, prisoner_data, remaining_text):
        """显示释放确认面板"""
        try:
            player_name = prisoner_data['player_name']
            reason = prisoner_data['reason']
            
            # 创建确认信息
            confirm_content = self.language_manager.GetText("RELEASE_CONFIRM_INFO").format(
                player_name, reason, remaining_text
            )
            
            # 创建确认面板
            confirm_panel = ActionForm(
                title=self.language_manager.GetText("RELEASE_CONFIRM_PANEL_TITLE"),
                content=confirm_content
            )
            
            # 添加确认释放按钮
            confirm_panel.add_button(
                self.language_manager.GetText("RELEASE_CONFIRM_BUTTON"),
                on_click=lambda sender: self._execute_release_player(sender, player_name)
            )
            
            # 添加取消按钮
            confirm_panel.add_button(
                self.language_manager.GetText("RELEASE_CANCEL_BUTTON"),
                on_click=lambda sender: self._show_release_player_select_panel(sender)
            )
            
            player.send_form(confirm_panel)
            
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Show release confirm panel error: {str(e)}")
            player.send_message(self.language_manager.GetText("PRISON_PANEL_ERROR"))
    
    def _execute_release_player(self, player, player_name):
        """执行释放玩家操作"""
        try:
            # 检查玩家是否还在监狱中
            if not self.api_is_player_imprisoned(player_name):
                result_form = ActionForm(
                    title=self.language_manager.GetText("JAIL_RESULT_PANEL_TITLE"),
                    content=self.language_manager.GetText("RELEASE_FAILED").format(player_name) + " (玩家已不在监狱中)",
                    on_close=lambda sender: self._show_prison_panel(sender)
                )
                player.send_form(result_form)
                return
            
            # 执行释放
            success = self.api_release_player(player_name)
            
            if success:
                result_content = self.language_manager.GetText("RELEASE_SUCCESS").format(player_name)
                # 全服广播释放消息
                self.server.broadcast_message(
                    self.language_manager.GetText("RELEASE_BROADCAST").format(player_name)
                )
            else:
                result_content = self.language_manager.GetText("RELEASE_FAILED").format(player_name)
            
            result_form = ActionForm(
                title=self.language_manager.GetText("JAIL_RESULT_PANEL_TITLE"),
                content=result_content,
                on_close=lambda sender: self._show_prison_panel(sender)
            )
            player.send_form(result_form)
            
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Execute release player error: {str(e)}")
            error_form = ActionForm(
                title=self.language_manager.GetText("JAIL_RESULT_PANEL_TITLE"),
                content=self.language_manager.GetText("PRISON_PANEL_ERROR"),
                on_close=lambda sender: self._show_prison_panel(sender)
            )
            player.send_form(error_form)
    
    # API 接口
    def api_is_player_imprisoned(self, player_name: str) -> bool:
        """
        检查玩家是否在坐牢
        :param player_name: 玩家名称
        :return: 如果玩家在坐牢返回True，否则返回False
        """
        try:
            # 查询玩家是否在服刑中
            prisoner_data = self.db_manager.query_one(
                "SELECT * FROM prisoners WHERE player_name = ? AND is_active = 1", 
                (player_name,)
            )
            
            if not prisoner_data:
                return False

            # 无期徒刑永不自动释放
            if self._is_life_sentence(prisoner_data['sentence_duration']):
                return True
            
            # 检查刑期是否已结束
            end_time = datetime.datetime.strptime(prisoner_data['sentence_end_time'], "%Y-%m-%d %H:%M:%S")
            current_time = datetime.datetime.now()
            
            if current_time >= end_time:
                # 刑期已结束，自动释放
                self._release_player(player_name)
                return False
            
            return True
            
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Check imprisoned status error: {str(e)}")
            return False
    
    def api_get_player_prison_info(self, player_name: str) -> dict:
        """
        获取玩家坐牢信息
        :param player_name: 玩家名称
        :return: 坐牢信息字典，如果不在坐牢返回None
        """
        try:
            if not self.api_is_player_imprisoned(player_name):
                return None
                
            prisoner_data = self.db_manager.query_one(
                "SELECT * FROM prisoners WHERE player_name = ? AND is_active = 1", 
                (player_name,)
            )
            
            if prisoner_data:
                is_life = self._is_life_sentence(prisoner_data['sentence_duration'])
                if is_life:
                    remaining_minutes = -1
                else:
                    end_time = datetime.datetime.strptime(prisoner_data['sentence_end_time'], "%Y-%m-%d %H:%M:%S")
                    remaining_minutes = max(0, int((end_time - datetime.datetime.now()).total_seconds() / 60))
                
                return {
                    'player_name': prisoner_data['player_name'],
                    'prison_time': prisoner_data['prison_time'],
                    'sentence_duration': prisoner_data['sentence_duration'],
                    'sentence_end_time': prisoner_data['sentence_end_time'],
                    'remaining_minutes': remaining_minutes,
                    'is_life_sentence': is_life,
                    'reason': prisoner_data['reason'],
                    'jailed_by': prisoner_data['jailed_by']
                }
            
            return None
            
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Get prison info error: {str(e)}")
            return None
    
    def api_jail_player(self, player_name: str, duration_minutes: int, reason: str, jailed_by: str) -> bool:
        """
        将玩家关进监狱
        :param player_name: 玩家名称
        :param duration_minutes: 坐牢时长（分钟），-1 表示无期徒刑
        :param reason: 入狱原因
        :param jailed_by: 执行者
        :return: 是否成功
        """
        try:
            # 检查玩家是否已经在坐牢
            if self.api_is_player_imprisoned(player_name):
                self._safe_log('warning', f"[ARCPrison] Player {player_name} is already imprisoned")
                return False
            
            # 获取玩家UUID（这里需要实现获取UUID的方法）
            player_uuid = self._get_player_uuid(player_name)
            if not player_uuid:
                self._safe_log('error', f"[ARCPrison] Cannot find UUID for player {player_name}")
                return False

            if duration_minutes != self.LIFE_SENTENCE_DURATION and duration_minutes <= 0:
                self._safe_log('error', f"[ARCPrison] Invalid jail duration: {duration_minutes}")
                return False
            
            current_time = datetime.datetime.now()
            if self._is_life_sentence(duration_minutes):
                end_time_str = self.LIFE_SENTENCE_END_TIME
            else:
                end_time = current_time + datetime.timedelta(minutes=duration_minutes)
                end_time_str = end_time.strftime("%Y-%m-%d %H:%M:%S")

            online_player = self.server.get_player(player_name)
            previous_permission = "member"
            player_xuid = ""
            if online_player is not None:
                previous_permission = self._get_player_bedrock_permission(online_player)
                player_xuid = str(getattr(online_player, "xuid", "") or "")
            
            prisoner_data = {
                'player_name': player_name,
                'player_uuid': player_uuid,
                'prison_time': current_time.strftime("%Y-%m-%d %H:%M:%S"),
                'sentence_duration': duration_minutes,
                'sentence_end_time': end_time_str,
                'reason': reason,
                'jailed_by': jailed_by,
                'previous_permission': previous_permission,
                'player_xuid': player_xuid,
                'is_active': 1
            }
            
            # 先清除旧的坐牢记录（如果存在）
            self.db_manager.delete(
                table='prisoners',
                where='player_name = ?',
                params=(player_name,)
            )
            
            # 插入新的坐牢记录
            if self.db_manager.insert("prisoners", prisoner_data):
                duration_text = "life" if self._is_life_sentence(duration_minutes) else f"{duration_minutes} minutes"
                self._safe_log('info', f"[ARCPrison] Player {player_name} jailed for {duration_text} by {jailed_by}. Reason: {reason}")
                
                # 如果玩家在线：游客权限 + 传送监狱（不改游戏模式）
                if online_player is not None:
                    self._apply_prisoner_restrictions(online_player)
                self._teleport_player_to_prison(player_name)
                
                return True
            else:
                self._safe_log('error', f"[ARCPrison] Failed to jail player {player_name}")
                return False
                
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Jail player error: {str(e)}")
            return False

    def api_quick_jail(
        self,
        player_name: str,
        duration_minutes: int | None = None,
        reason: str = "",
        jailed_by: str = "弧光天星",
        announce: bool = True,
        duration_text: str = "",
    ) -> dict:
        """一键入狱：时长/原因可空，走配置默认值。供指令、弧光天星、AstrBot 调用。"""
        resolved = self._resolve_player_name(player_name)
        if not resolved:
            return {"ok": False, "error": "玩家名为空"}
        if not self._prison_position_ready():
            return {"ok": False, "error": self.language_manager.GetText("PRISON_NOT_SET")}
        if self.api_is_player_imprisoned(resolved):
            return {
                "ok": False,
                "error": self.language_manager.GetText("PLAYER_ALREADY_JAILED").format(resolved),
            }
        if duration_minutes is None and str(duration_text or "").strip():
            duration_minutes = self._parse_jail_duration(duration_text)
            if duration_minutes is None:
                return {"ok": False, "error": self.language_manager.GetText("TIME_MUST_POSITIVE")}
        if duration_minutes is None:
            duration_minutes = self._default_quick_jail_duration()
        elif duration_minutes != self.LIFE_SENTENCE_DURATION and duration_minutes <= 0:
            return {"ok": False, "error": self.language_manager.GetText("TIME_MUST_POSITIVE")}
        reason_text = str(reason or "").strip() or self._default_quick_jail_reason()
        executor = str(jailed_by or "").strip() or "弧光天星"
        if not self.api_jail_player(resolved, duration_minutes, reason_text, executor):
            return {
                "ok": False,
                "error": self.language_manager.GetText("JAIL_FAILED").format(resolved),
            }
        if announce:
            text = self._announce_jail(resolved, duration_minutes, reason_text)
        elif self._is_life_sentence(duration_minutes):
            text = self.language_manager.GetText("JAIL_SUCCESS_LIFE").format(resolved)
        else:
            text = self.language_manager.GetText("JAIL_SUCCESS").format(resolved, duration_minutes)
        return {"ok": True, "text": text, "player_name": resolved}

    def api_quick_release(self, player_name: str, announce: bool = True) -> dict:
        """释放在押玩家，返回可供 AI 阅读的结果。"""
        resolved = self._resolve_player_name(player_name)
        if not resolved:
            return {"ok": False, "error": "玩家名为空"}
        if not self.api_is_player_imprisoned(resolved):
            return {
                "ok": False,
                "error": self.language_manager.GetText("RELEASE_FAILED").format(resolved),
            }
        if not self.api_release_player(resolved):
            return {
                "ok": False,
                "error": self.language_manager.GetText("RELEASE_FAILED").format(resolved),
            }
        text = self.language_manager.GetText("RELEASE_SUCCESS").format(resolved)
        if announce:
            self.server.broadcast_message(
                self.language_manager.GetText("RELEASE_BROADCAST").format(resolved)
            )
        return {"ok": True, "text": text, "player_name": resolved}

    def api_format_prisoners_text(self) -> str:
        """当前在押名单的纯文本，供弧光天星 / AstrBot 工具使用。"""
        prisoners = self.api_get_all_imprisoned_players()
        if not prisoners:
            return self.language_manager.GetText("PRISON_PANEL_NO_PRISONERS")
        lines = [f"当前在押 {len(prisoners)} 人:"]
        for item in prisoners:
            name = item.get("player_name") or "?"
            reason = item.get("reason") or self.language_manager.GetText("NO_REASON_SPECIFIED")
            online = "在线" if item.get("is_online") else "离线"
            if item.get("is_life_sentence") or item.get("sentence_duration") == self.LIFE_SENTENCE_DURATION:
                remain = self.language_manager.GetText("PRISON_PANEL_LIFE_SENTENCE")
            else:
                remain = f"{item.get('remaining_minutes', 0)} 分钟"
            lines.append(f"• {name}  剩余:{remain}  原因:{reason}  [{online}]")
        return "\n".join(lines)
    
    def api_release_player(self, player_name: str) -> bool:
        """
        手动释放玩家（API接口）
        :param player_name: 玩家名称
        :return: 是否成功
        """
        if not self.api_is_player_imprisoned(player_name):
            return False
        
        return self._release_player(player_name)
    
    def api_get_all_imprisoned_players(self) -> list:
        """
        获取当前所有坐牢玩家的信息
        :return: 包含所有在押犯人信息的列表，每个元素是包含详细信息的字典
        """
        try:
            # 获取所有在监狱的玩家
            imprisoned_players = self.db_manager.query_all(
                "SELECT * FROM prisoners WHERE is_active = 1 ORDER BY sentence_end_time ASC"
            )
            
            if not imprisoned_players:
                return []
            
            result = []
            current_time = datetime.datetime.now()
            
            for prisoner_data in imprisoned_players:
                try:
                    is_life = self._is_life_sentence(prisoner_data['sentence_duration'])
                    if is_life:
                        remaining_minutes = -1
                    else:
                        end_time = datetime.datetime.strptime(prisoner_data['sentence_end_time'], "%Y-%m-%d %H:%M:%S")
                        remaining_minutes = int((end_time - current_time).total_seconds() / 60)
                        
                        # 如果刑期已结束，自动释放并跳过
                        if remaining_minutes <= 0:
                            self._release_player(prisoner_data['player_name'])
                            continue
                    
                    # 构建玩家信息
                    player_info = {
                        'player_name': prisoner_data['player_name'],
                        'player_uuid': prisoner_data['player_uuid'],
                        'prison_time': prisoner_data['prison_time'],
                        'sentence_duration': prisoner_data['sentence_duration'],
                        'sentence_end_time': prisoner_data['sentence_end_time'],
                        'remaining_minutes': remaining_minutes,
                        'remaining_hours': 0 if is_life else remaining_minutes // 60,
                        'remaining_minutes_mod': 0 if is_life else remaining_minutes % 60,
                        'is_life_sentence': is_life,
                        'reason': prisoner_data['reason'],
                        'jailed_by': prisoner_data['jailed_by'],
                        'is_online': self.server.get_player(prisoner_data['player_name']) is not None
                    }
                    
                    result.append(player_info)
                    
                except Exception as e:
                    self._safe_log('error', f"[ARCPrison] Error processing prisoner data for {prisoner_data.get('player_name', 'Unknown')}: {str(e)}")
                    continue
            
            return result
            
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Get all imprisoned players error: {str(e)}")
            return []
    
    # 辅助方法
    def _release_player(self, player_name: str) -> bool:
        """
        释放玩家（内部方法）
        :param player_name: 玩家名称
        :return: 是否成功
        """
        try:
            prisoner_data = self.db_manager.query_one(
                "SELECT * FROM prisoners WHERE player_name = ? AND is_active = 1",
                (player_name,)
            )
            previous_permission = "member"
            player_xuid = ""
            if prisoner_data:
                previous_permission = prisoner_data.get("previous_permission") or "member"
                player_xuid = str(prisoner_data.get("player_xuid") or "")

            # 直接删除坐牢记录
            success = self.db_manager.delete(
                table='prisoners',
                where='player_name = ? AND is_active = 1',
                params=(player_name,)
            )
            
            if success:
                self._safe_log('info', f"[ARCPrison] Player {player_name} has been released and prison record deleted")
                
                online_player = self.server.get_player(player_name)
                if online_player is not None:
                    # 在线：恢复权限并传送出狱点
                    if not player_xuid:
                        player_xuid = str(getattr(online_player, "xuid", "") or "")
                    self._remove_prisoner_restrictions(
                        previous_permission,
                        player=online_player,
                        player_xuid=player_xuid,
                        player_name=player_name,
                    )
                    if not self._teleport_player_to_release_point(player_name):
                        online_player.send_message(self.language_manager.GetText("PLAYER_RELEASED"))
                else:
                    # 离线：仍写回 permissions.json，避免下次进服卡在 visitor
                    self._remove_prisoner_restrictions(
                        previous_permission,
                        player=None,
                        player_xuid=player_xuid,
                        player_name=player_name,
                    )
                
            return success
            
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Release player error: {str(e)}")
            return False
    
    @staticmethod
    def generate_tp_command_to_position(player_name: str, position: tuple, dimension: str = 'overworld'):
        """
        生成传送命令
        :param player_name: 玩家名称
        :param position: 位置元组 (x, y, z)
        :param dimension: 维度名称
        :return: 传送命令字符串
        """
        formatted_name = f'"{player_name}"' if ' ' in player_name else player_name
        formatted_dimension = ARCPrisonPlugin.format_dimension_name(dimension)
        return f'execute in {formatted_dimension} run tp {formatted_name} {" ".join([str(int(_)) for _ in position])}'
    
    @staticmethod
    def format_dimension_name(dimension: str) -> str:
        """
        将完整的维度名称转换为execute命令所需的格式
        :param dimension: 完整维度名称 (如 'minecraft:overworld')
        :return: 简化的维度名称 (如 'overworld')
        """
        # 明确的维度名称映射，确保正确处理
        dimension_mapping = {
            # 标准Minecraft格式
            'minecraft:overworld': 'overworld',
            'minecraft:the_nether': 'the_nether', 
            'minecraft:the_end': 'the_end',
            # EndStone可能的格式
            'Overworld': 'overworld',
            'TheNether': 'the_nether',
            'TheEnd': 'the_end',
            # 其他可能的格式
            'overworld': 'overworld',
            'the_nether': 'the_nether',
            'the_end': 'the_end',
            'nether': 'the_nether',
            'end': 'the_end'
        }
        
        # 如果在映射表中，直接返回映射的值
        if dimension in dimension_mapping:
            return dimension_mapping[dimension]
        
        # 否则使用通用的处理方式（去掉命名空间前缀）
        if ':' in dimension:
            return dimension.split(':')[1]
        return dimension
    
    def _get_player_uuid(self, player_name: str) -> str:
        """
        获取玩家UUID（需要根据实际情况实现）
        :param player_name: 玩家名称
        :return: 玩家UUID
        """
        # 如果玩家在线，直接获取UUID
        online_player = self.server.get_player(player_name)
        if online_player is not None:
            return str(online_player.unique_id)
        
        # 如果玩家不在线，返回玩家名作为临时UUID
        # 实际项目中可能需要从其他地方获取或存储UUID
        return f"offline_{player_name}"
    
    def _teleport_player_to_prison(self, player_name: str) -> bool:
        """
        将玩家传送到监狱
        :param player_name: 玩家名称
        :return: 是否成功
        """
        try:
            # 获取监狱位置
            prison_pos = self.db_manager.query_one("SELECT * FROM prison_positions ORDER BY id DESC LIMIT 1")
            if not prison_pos:
                self._safe_log('warning', "[ARCPrison] No prison position set")
                return False
            
            # 如果玩家在线，传送到监狱
            online_player = self._resolve_online_player(name=player_name)
            if online_player is not None:
                # 生成传送命令
                position = (prison_pos['prison_x'], prison_pos['prison_y'], prison_pos['prison_z'])
                tp_command = self.generate_tp_command_to_position(player_name, position, prison_pos['prison_dimension'])
                
                # 执行传送命令
                self.server.dispatch_command(self.server.command_sender, tp_command)
                
                prison_info = self.api_get_player_prison_info(player_name)
                reason = prison_info['reason'] if prison_info else self.language_manager.GetText("UNKNOWN_REASON")
                online_player.send_message(self.language_manager.GetText("JAILED_MESSAGE").format(reason))
                self._safe_log('info', f"[ARCPrison] Player {player_name} teleported to prison at ({prison_pos['prison_x']:.2f}, {prison_pos['prison_y']:.2f}, {prison_pos['prison_z']:.2f}) using command: {tp_command}")
                return True
            
            return False
            
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Teleport to prison error: {str(e)}")
            return False
    
    def _teleport_player_to_release_point(self, player_name: str) -> bool:
        """
        将玩家传送到出狱点
        :param player_name: 玩家名称
        :return: 是否成功
        """
        try:
            # 获取出狱位置
            prison_config = self.db_manager.query_one("SELECT * FROM prison_positions ORDER BY id DESC LIMIT 1")
            if not prison_config or not prison_config.get('release_x'):
                self._safe_log('warning', "[ARCPrison] No release position set")
                return False
            
            # 如果玩家在线，传送到出狱点
            online_player = self._resolve_online_player(name=player_name)
            if online_player is not None:
                # 生成传送命令
                position = (prison_config['release_x'], prison_config['release_y'], prison_config['release_z'])
                tp_command = self.generate_tp_command_to_position(player_name, position, prison_config['release_dimension'])
                
                # 执行传送命令
                self.server.dispatch_command(self.server.command_sender, tp_command)
                
                online_player.send_message(self.language_manager.GetText("RELEASED_TELEPORTED"))
                self._safe_log('info', f"[ARCPrison] Player {player_name} teleported to release point at ({prison_config['release_x']:.2f}, {prison_config['release_y']:.2f}, {prison_config['release_z']:.2f}) using command: {tp_command}")
                return True
            
            return False
            
        except Exception as e:
            self._safe_log('error', f"[ARCPrison] Teleport to release point error: {str(e)}")
            return False
    
    def _calculate_manhattan_distance(self, pos1, pos2):
        """计算曼哈顿距离"""
        x1, y1, z1 = pos1
        x2, y2, z2 = pos2
        return abs(x1 - x2) + abs(y1 - y2) + abs(z1 - z2)
    