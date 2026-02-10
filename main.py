# main.py
import asyncio
import pygame
import random
import os
import csv
import math
from dataclasses import dataclass, field
from typing import List, Optional

# ============== DATA MODEL ==============

@dataclass
class Card:
    name: str                  # compound name
    number: float              # boiling point (°C)
    image_key: str             # image filename base (e.g., "water" -> water.png)

@dataclass
class Player:
    id: int
    score: int = 0

@dataclass
class GameLogic:
    num_players: int
    num_stages: int
    num_unknown_cards: int          # 1..3 (candidate cards shown each turn)
    deck: List[Card]
    players: List[Player] = field(init=False)
    timeline: List[Card] = field(init=False)
    current_stage: int = field(default=1, init=False)
    current_player_index: int = field(default=0, init=False)
    candidate_cards: List[Card] = field(default_factory=list, init=False)
    game_over: bool = field(default=False, init=False)

    def __post_init__(self):
        self.players = [Player(id=i + 1) for i in range(self.num_players)]
        self._initialize_timeline()
        self._draw_new_candidates()

    def _initialize_timeline(self):
        # Keeping initial known cards at 3
        initial_cards = random.sample(self.deck, 3)
        for c in initial_cards:
            self.deck.remove(c)
        self.timeline = sorted(initial_cards, key=lambda c: c.number)

    def _draw_new_candidates(self, k: Optional[int] = None):
        # Default to configured number of unknown cards
        if k is None:
            k = self.num_unknown_cards
        draw_count = min(k, len(self.deck))
        self.candidate_cards = random.sample(self.deck, draw_count)

    def _check_insertion_correct(self, candidate: Card, insertion_index: int) -> bool:
        new_timeline = self.timeline[:insertion_index] + [candidate] + self.timeline[insertion_index:]
        return all(new_timeline[i].number < new_timeline[i + 1].number
                   for i in range(len(new_timeline) - 1))

    def handle_guess(self, candidate: Card, insertion_index: int) -> bool:
        if self.game_over:
            return False

        correct = self._check_insertion_correct(candidate, insertion_index)
        if correct:
            self.players[self.current_player_index].score += 1
            self.timeline.insert(insertion_index, candidate)
            if candidate in self.deck:
                self.deck.remove(candidate)

        self._advance_turn()
        return correct

    def _advance_turn(self):
        self.current_player_index += 1
        if self.current_player_index >= self.num_players:
            self.current_player_index = 0
            self.current_stage += 1

        if self.current_stage > self.num_stages:
            self.game_over = True
            return

        self._draw_new_candidates()

    def current_player(self) -> Player:
        return self.players[self.current_player_index]

    def winner_ids(self) -> List[int]:
        max_score = max(p.score for p in self.players)
        return [p.id for p in self.players if p.score == max_score]


# ============== LOAD CSV ==============

def load_compound_deck_from_csv(csv_filename: str) -> List[Card]:
    deck: List[Card] = []

    with open(csv_filename, newline="", encoding="utf-8") as f:
        reader = csv.reader(f, delimiter=";")
        for row in reader:
            if len(row) < 3:
                continue

            try:
                bp = float(row[0].strip())
            except ValueError:
                continue

            name = row[1].strip()
            image_key = row[2].strip()

            if name and image_key:
                deck.append(Card(name=name, number=bp, image_key=image_key))

    if len(deck) < 3:
        raise ValueError("CSV must contain at least 3 valid entries.")

    random.shuffle(deck)
    return deck

def count_valid_entries_in_csv(csv_filename: str) -> int:
    """Counts valid rows using the same validity criteria as load_compound_deck_from_csv."""
    count = 0
    with open(csv_filename, newline="", encoding="utf-8") as f:
        reader = csv.reader(f, delimiter=";")
        for row in reader:
            if len(row) < 3:
                continue
            try:
                float(row[0].strip())
            except ValueError:
                continue
            name = row[1].strip()
            image_key = row[2].strip()
            if name and image_key:
                count += 1
    return count


# ============== PYGAME UI ==============

class GameUI:
    def __init__(self, logic: GameLogic, image_folder: str = "images", csv_filename: str = "boiling-point.csv"):
        pygame.init()
        self.logic = logic
        self.image_folder = image_folder
        self.csv_filename = csv_filename

        # Count valid CSV entries once for computing max stages
        self.csv_entry_count = count_valid_entries_in_csv(self.csv_filename)

        # -------- FULLSCREEN --------
        fullscreen = True
        if fullscreen:
            self.screen = pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        else:
            self.screen = pygame.display.set_mode((1100, 700))

        self.WIDTH, self.HEIGHT = self.screen.get_size()
        pygame.display.set_caption("Order It")

        self.clock = pygame.time.Clock()
        self.font = pygame.font.SysFont(None, 28)
        self.small_font = pygame.font.SysFont(None, 22)
        self.big_font = pygame.font.SysFont(None, 42)
        self.credits_font = pygame.font.SysFont(None, 22)

        # Colors
        self.BG = (30, 30, 50)
        self.CARD_KNOWN = (70, 130, 180)
        self.CARD_CANDIDATE = (180, 130, 70)
        self.CARD_SELECTED = (220, 180, 50)
        self.SLOT_COLOR = (80, 200, 120)
        self.TEXT = (240, 240, 240)
        self.SCORE_BG = (50, 50, 80)
        self.MESSAGE_COLOR = (255, 255, 0)

        # Menu colors
        self.MENU_PANEL = (40, 40, 70)
        self.BTN = (90, 90, 140)
        self.BTN_HOVER = (120, 120, 180)

        # -------- Card layout (relative to screen) --------
        self._recalc_layout()

        # ---- Background image ----
        # Put the periodic table image at: images/periodic_table_bg.png
        self.background_image: Optional[pygame.Surface] = None
        self.background_path = "periodic_table_bg.png"
        self._load_background()

        # Scrolling for long timelines
        self.timeline_scroll_x = 0.0

        # --- Accelerated scrolling state ---
        self.holding_left = False
        self.holding_right = False
        self.scroll_speed = 0.0
        self.scroll_acceleration = 1.5
        self.scroll_max_speed = 40.0

        # Selection / feedback
        self.selected_candidate: Optional[Card] = None
        self.last_message: str = ""

        # ---- Feedback image overlay (correct/incorrect) ----
        self.feedback_image_correct: Optional[pygame.Surface] = None
        self.feedback_image_incorrect: Optional[pygame.Surface] = None
        self.feedback_image: Optional[pygame.Surface] = None
        self.feedback_timer: int = 0  # timestamp when feedback should disappear

        # ---- Main menu state ----
        self.in_menu = True
        self.menu_num_players = self.logic.num_players
        self.menu_num_stages = self.logic.num_stages
        self.menu_num_unknown = self.logic.num_unknown_cards

        # Button rects (initialized later)
        self.btn_players_minus = pygame.Rect(0, 0, 0, 0)
        self.btn_players_plus  = pygame.Rect(0, 0, 0, 0)
        self.btn_stages_minus  = pygame.Rect(0, 0, 0, 0)
        self.btn_stages_plus   = pygame.Rect(0, 0, 0, 0)
        self.btn_unknown_minus = pygame.Rect(0, 0, 0, 0)
        self.btn_unknown_plus  = pygame.Rect(0, 0, 0, 0)
        self.btn_start         = pygame.Rect(0, 0, 0, 0)
        self.btn_quit          = pygame.Rect(0, 0, 0, 0)

        # Image cache: {image_key: Surface}
        self.images = {}
        self._load_images()
        self._load_feedback_images()

    def _recalc_layout(self):
        self.card_width = int(self.WIDTH * 0.18)
        self.card_height = int(self.HEIGHT * 0.26)
        self.timeline_y = int(self.HEIGHT * 0.25)
        self.candidate_y = int(self.HEIGHT * 0.62)
        self.timeline_margin_left = int(self.WIDTH * 0.05)
        self.card_spacing = int(self.WIDTH * 0.02)

    # ---- Background + credits ----

    def _load_background(self):
        """Load + scale the periodic table background to fill the screen."""
        base_dir = os.path.dirname(os.path.abspath(__file__))
        img_dir = os.path.join(base_dir, self.image_folder)
        path = os.path.join(img_dir, self.background_path)

        if os.path.exists(path):
            try:
                img = pygame.image.load(path).convert()
                self.background_image = pygame.transform.smoothscale(img, (self.WIDTH, self.HEIGHT))
            except Exception:
                self.background_image = None
        else:
            self.background_image = None

    def draw_background(self):
        """Draw background image if available, else fallback to solid color."""
        if self.background_image:
            self.screen.blit(self.background_image, (0, 0))
        else:
            self.screen.fill(self.BG)

    def draw_credits_overlay(self):
        """Permanent credits overlay (visible while playing)."""
        credits_lines = [
            "Credits:",
            "Dr. T. Aleksandrov",
            "Dr. H. Dokov",
        ]

        padding = 10
        line_h = 22
        box_w = 270
        box_h = padding * 2 + line_h * len(credits_lines)

        # Bottom-right corner
        x = self.WIDTH - box_w - 20
        y = self.HEIGHT - box_h - 20

        # Semi-transparent panel
        panel = pygame.Surface((box_w, box_h), pygame.SRCALPHA)
        panel.fill((0, 0, 0, 140))
        self.screen.blit(panel, (x, y))

        ty = y + padding
        for line in credits_lines:
            text = self.credits_font.render(line, True, self.TEXT)
            self.screen.blit(text, (x + padding, ty))
            ty += line_h

    def _handle_fullscreen_toggle(self):
        """Recompute layout + rescale assets after toggling fullscreen."""
        self.screen = pygame.display.get_surface()
        self.WIDTH, self.HEIGHT = self.screen.get_size()
        self._recalc_layout()
        self._load_background()
        self._load_feedback_images()
        self.images = {}
        self._load_images()
        self.clamp_scroll()

    # ---- Menu helpers ----

    def max_stages_for_players(self, num_players: int) -> int:
        if num_players <= 0:
            return 1
        # Requirement: floor(#entries / num_players)
        m = self.csv_entry_count // num_players
        return max(1, m)

    def clamp_menu_values(self):
        self.menu_num_players = max(1, min(11, self.menu_num_players))
        self.menu_num_unknown = max(1, min(3, self.menu_num_unknown))
        max_stages = self.max_stages_for_players(self.menu_num_players)
        self.menu_num_stages = max(1, min(max_stages, self.menu_num_stages))

    # ---- Game reset / start ----

    def _new_game(self, num_players: int, num_stages: int, num_unknown_cards: int):
        deck = load_compound_deck_from_csv(self.csv_filename)
        self.logic = GameLogic(
            num_players=num_players,
            num_stages=num_stages,
            num_unknown_cards=num_unknown_cards,
            deck=deck
        )

        # Reset UI state
        self.timeline_scroll_x = 0.0
        self.holding_left = False
        self.holding_right = False
        self.scroll_speed = 0.0
        self.selected_candidate = None
        self.last_message = ""
        self.feedback_image = None
        self.feedback_timer = 0

        # Reload images for the new deck/timeline (card size might depend on screen)
        self.images = {}
        self._load_images()
        self._load_feedback_images()

    # ---- Feedback helpers ----

    def _load_feedback_images(self):
        base_dir = os.path.dirname(os.path.abspath(__file__))
        img_dir = os.path.join(base_dir, self.image_folder)

        def load_feedback(name: str) -> Optional[pygame.Surface]:
            path = os.path.join(img_dir, name)
            if os.path.exists(path):
                try:
                    img = pygame.image.load(path).convert_alpha()
                    target_w = int(self.WIDTH * 0.2)
                    scale_factor = target_w / img.get_width()
                    target_h = int(img.get_height() * scale_factor)
                    img = pygame.transform.smoothscale(img, (target_w, target_h))
                    return img
                except Exception:
                    return None
            return None

        self.feedback_image_correct = load_feedback("correct.png")
        self.feedback_image_incorrect = load_feedback("incorrect.png")

    def show_feedback(self, correct: bool, duration_ms: int = 1500):
        if correct and self.feedback_image_correct is not None:
            self.feedback_image = self.feedback_image_correct
        elif (not correct) and self.feedback_image_incorrect is not None:
            self.feedback_image = self.feedback_image_incorrect
        else:
            self.feedback_image = None

        if self.feedback_image is not None:
            self.feedback_timer = pygame.time.get_ticks() + duration_ms

    # ---- Image loading for cards ----

    def _load_images(self):
        base_dir = os.path.dirname(os.path.abspath(__file__))
        img_dir = os.path.join(base_dir, self.image_folder)

        for card in self.logic.deck + self.logic.timeline:
            key = card.image_key
            if key in self.images:
                continue

            filename = f"{key}.png"
            path = os.path.join(img_dir, filename)

            if os.path.exists(path):
                try:
                    img = pygame.image.load(path).convert_alpha()
                    img = pygame.transform.smoothscale(
                        img,
                        (self.card_width - 20, self.card_height // 2)
                    )
                    self.images[key] = img
                except Exception:
                    pass

    # ---- Layout helper functions ----

    def clamp_scroll(self):
        total_cards = len(self.logic.timeline)
        if total_cards == 0:
            self.timeline_scroll_x = 0
            return

        total_width = total_cards * (self.card_width + self.card_spacing)
        visible_width = self.WIDTH - 2 * self.timeline_margin_left

        if total_width <= visible_width:
            self.timeline_scroll_x = 0
        else:
            min_scroll = visible_width - total_width
            self.timeline_scroll_x = max(min(self.timeline_scroll_x, 0), min_scroll)

    def get_timeline_rects(self):
        rects = []
        x = self.timeline_margin_left + self.timeline_scroll_x

        for _card in self.logic.timeline:
            rects.append(pygame.Rect(x, self.timeline_y, self.card_width, self.card_height))
            x += self.card_width + self.card_spacing

        return rects

    def get_candidate_rects(self):
        rects = []
        if not self.logic.candidate_cards:
            return rects

        total_width = len(self.logic.candidate_cards) * (self.card_width + self.card_spacing) - self.card_spacing
        start_x = (self.WIDTH - total_width) // 2

        x = start_x
        for _card in self.logic.candidate_cards:
            rects.append(pygame.Rect(x, self.candidate_y, self.card_width, self.card_height))
            x += self.card_width + self.card_spacing

        return rects

    def get_insertion_slots(self, rects):
        slots = []
        slot_w = int(self.card_width * 0.28)
        slot_h = self.card_height + int(self.HEIGHT * 0.04)
        y = self.timeline_y - int(self.HEIGHT * 0.02)

        if not rects:
            center = self.WIDTH // 2
            slots.append((pygame.Rect(center - slot_w // 2, y, slot_w, slot_h), 0))
            return slots

        first = rects[0]
        slots.append((pygame.Rect(first.left - slot_w - 10, y, slot_w, slot_h), 0))

        for i in range(len(rects) - 1):
            mid_x = (rects[i].right + rects[i + 1].left) // 2
            slots.append((pygame.Rect(mid_x - slot_w // 2, y, slot_w, slot_h), i + 1))

        last = rects[-1]
        slots.append((pygame.Rect(last.right + 10, y, slot_w, slot_h), len(rects)))

        return slots

    # ---- Drawing (cards/game) ----

    def draw_card(self, rect, card: Card, known: bool, selected: bool):
        color = (
            self.CARD_SELECTED if selected
            else self.CARD_KNOWN if known
            else self.CARD_CANDIDATE
        )

        pygame.draw.rect(self.screen, color, rect, border_radius=10)
        pygame.draw.rect(self.screen, (0, 0, 0), rect, 2, border_radius=10)

        img = self.images.get(card.image_key)
        y_text = rect.y + 8
        if img:
            img_rect = img.get_rect()
            img_rect.topleft = (rect.x + 10, rect.y + 8)
            self.screen.blit(img, img_rect)
            y_text = img_rect.bottom + 6

        name_text = self.small_font.render(card.name, True, self.TEXT)
        self.screen.blit(name_text, (rect.x + 8, y_text))

        if known:
            bp_text = self.small_font.render(f"{card.number} °C", True, self.TEXT)
        else:
            bp_text = self.small_font.render("Boiling point hidden", True, self.TEXT)

        self.screen.blit(bp_text, (rect.x + 8, rect.y + rect.height - 26))

    def draw_scores(self):
        panel = pygame.Rect(self.WIDTH - 260, 20, 240, 260)
        pygame.draw.rect(self.screen, self.SCORE_BG, panel, border_radius=10)
        pygame.draw.rect(self.screen, (0, 0, 0), panel, 2)

        title = self.font.render("Scores", True, self.TEXT)
        self.screen.blit(title, (panel.x + 10, panel.y + 10))

        y = panel.y + 45
        for p in self.logic.players:
            line = self.small_font.render(f"Player {p.id}: {p.score}", True, self.TEXT)
            self.screen.blit(line, (panel.x + 10, y))
            y += 22

    def draw_hud(self):
        if not self.logic.game_over:
            stage = f"Stage: {self.logic.current_stage}/{self.logic.num_stages}"
            turn = f"Player: {self.logic.current_player().id}"
        else:
            stage = "GAME OVER"
            winners = self.logic.winner_ids()
            turn = "Winner(s): " + ", ".join(str(w) for w in winners) + "   (Press M for menu)"

        self.screen.blit(self.big_font.render(stage, True, self.TEXT), (40, 20))
        self.screen.blit(self.font.render(turn, True, self.TEXT), (40, 70))

        if self.last_message:
            self.screen.blit(self.font.render(self.last_message, True, self.MESSAGE_COLOR), (40, 120))

    def draw_instructions(self):
        lines = [
            "Click a candidate compound (bottom).",
            "Hold LEFT/RIGHT or use mouse wheel to scroll known sequence.",
            "After selecting a card, click a numbered green slot.",
            "F11 toggles fullscreen.",
            "ESC clears selection.",
            "Press M to return to menu (also works after game over).",
        ]
        y = self.HEIGHT - 145
        for line in lines:
            t = self.small_font.render(line, True, self.TEXT)
            self.screen.blit(t, (40, y))
            y += 22

    # ---- Drawing (menu) ----

    def _draw_button(self, rect: pygame.Rect, text: str, mouse_pos):
        hovering = rect.collidepoint(mouse_pos)
        color = self.BTN_HOVER if hovering else self.BTN
        pygame.draw.rect(self.screen, color, rect, border_radius=10)
        pygame.draw.rect(self.screen, (0, 0, 0), rect, 2, border_radius=10)
        t = self.font.render(text, True, self.TEXT)
        self.screen.blit(t, t.get_rect(center=rect.center))

    def draw_menu(self):
        self.clamp_menu_values()

        self.draw_background()
        mouse_pos = pygame.mouse.get_pos()

        panel_w = int(self.WIDTH * 0.60)
        panel_h = int(self.HEIGHT * 0.62)
        panel = pygame.Rect((self.WIDTH - panel_w) // 2, (self.HEIGHT - panel_h) // 2, panel_w, panel_h)

        pygame.draw.rect(self.screen, self.MENU_PANEL, panel, border_radius=16)
        pygame.draw.rect(self.screen, (0, 0, 0), panel, 2, border_radius=16)

        title = self.big_font.render("Order It", True, self.TEXT)
        self.screen.blit(title, title.get_rect(center=(panel.centerx, panel.y + 60)))

        # Rows
        row_y1 = panel.y + 140
        row_y2 = panel.y + 215
        row_y3 = panel.y + 290
        label_x = panel.x + 70
        value_x = panel.centerx + 40

        btn_w, btn_h = 60, 44

        # Players
        self.screen.blit(self.font.render("Players", True, self.TEXT), (label_x, row_y1))
        self.screen.blit(self.big_font.render(str(self.menu_num_players), True, self.TEXT), (value_x, row_y1 - 10))
        self.btn_players_minus = pygame.Rect(value_x - 100, row_y1 - 6, btn_w, btn_h)
        self.btn_players_plus  = pygame.Rect(value_x + 100, row_y1 - 6, btn_w, btn_h)

        # Stages (1..max_stages)
        max_stages = self.max_stages_for_players(self.menu_num_players)
        self.screen.blit(self.font.render(f"Stages (max {max_stages})", True, self.TEXT), (label_x, row_y2))
        self.screen.blit(self.big_font.render(str(self.menu_num_stages), True, self.TEXT), (value_x, row_y2 - 10))
        self.btn_stages_minus = pygame.Rect(value_x - 100, row_y2 - 6, btn_w, btn_h)
        self.btn_stages_plus  = pygame.Rect(value_x + 100, row_y2 - 6, btn_w, btn_h)

        # Unknown cards (1..3)
        self.screen.blit(self.font.render("Unknown cards", True, self.TEXT), (label_x, row_y3))
        self.screen.blit(self.big_font.render(str(self.menu_num_unknown), True, self.TEXT), (value_x, row_y3 - 10))
        self.btn_unknown_minus = pygame.Rect(value_x - 100, row_y3 - 6, btn_w, btn_h)
        self.btn_unknown_plus  = pygame.Rect(value_x + 100, row_y3 - 6, btn_w, btn_h)

        # Start / Quit
        self.btn_start = pygame.Rect(panel.centerx - 160, panel.bottom - 120, 320, 56)
        self.btn_quit  = pygame.Rect(panel.centerx - 160, panel.bottom - 55, 320, 44)

        self._draw_button(self.btn_players_minus, "-", mouse_pos)
        self._draw_button(self.btn_players_plus,  "+", mouse_pos)
        self._draw_button(self.btn_stages_minus,  "-", mouse_pos)
        self._draw_button(self.btn_stages_plus,   "+", mouse_pos)
        self._draw_button(self.btn_unknown_minus, "-", mouse_pos)
        self._draw_button(self.btn_unknown_plus,  "+", mouse_pos)
        self._draw_button(self.btn_start, "START", mouse_pos)
        self._draw_button(self.btn_quit,  "QUIT", mouse_pos)

        # Help
        help_lines = [
            "Mouse: click +/- to change values.",
            "Keyboard: A/D = players, J/L = stages, U/O = unknown cards, ENTER = start, ESC = quit.",
        ]
        y = panel.bottom - 165
        for line in help_lines:
            t = self.small_font.render(line, True, self.TEXT)
            self.screen.blit(t, (panel.x + 70, y))
            y += 22

        pygame.display.flip()

    def render(self):
        if self.in_menu:
            self.draw_menu()
            return

        # === Accelerated scrolling update (per frame) ===
        if self.holding_left and not self.holding_right:
            self.scroll_speed += self.scroll_acceleration
        elif self.holding_right and not self.holding_left:
            self.scroll_speed -= self.scroll_acceleration
        else:
            self.scroll_speed *= 0.7
            if abs(self.scroll_speed) < 0.5:
                self.scroll_speed = 0.0

        self.scroll_speed = max(-self.scroll_max_speed, min(self.scroll_speed, self.scroll_max_speed))
        self.timeline_scroll_x += self.scroll_speed
        self.clamp_scroll()

        self.draw_background()

        self.draw_hud()
        self.draw_scores()
        self.draw_instructions()
        self.draw_credits_overlay()

        timeline_rects = self.get_timeline_rects()

        for card, rect in zip(self.logic.timeline, timeline_rects):
            self.draw_card(rect, card, known=True, selected=False)

        if self.selected_candidate and not self.logic.game_over:
            slots = self.get_insertion_slots(timeline_rects)
            for rect, idx in slots:
                pygame.draw.rect(self.screen, self.SLOT_COLOR, rect, border_radius=8)
                pygame.draw.rect(self.screen, (0, 0, 0), rect, 2, border_radius=8)
                num_text = self.font.render(str(idx + 1), True, (0, 0, 0))
                self.screen.blit(num_text, num_text.get_rect(center=rect.center))

        for card, rect in zip(self.logic.candidate_cards, self.get_candidate_rects()):
            self.draw_card(rect, card, known=False, selected=(self.selected_candidate is card))

        if self.feedback_image is not None:
            now = pygame.time.get_ticks()
            if now < self.feedback_timer:
                fb_rect = self.feedback_image.get_rect(center=(self.WIDTH // 2, self.HEIGHT // 2))
                self.screen.blit(self.feedback_image, fb_rect)
            else:
                self.feedback_image = None

        pygame.display.flip()

    # ---- Event Handling ----

    def handle_click(self, pos):
        if self.logic.game_over:
            return

        if self.selected_candidate is None:
            for card, rect in zip(self.logic.candidate_cards, self.get_candidate_rects()):
                if rect.collidepoint(pos):
                    self.selected_candidate = card
                    self.last_message = f"Selected: {card.name}"
                    return
        else:
            slots = self.get_insertion_slots(self.get_timeline_rects())
            for rect, idx in slots:
                if rect.collidepoint(pos):
                    correct = self.logic.handle_guess(self.selected_candidate, idx)
                    if correct:
                        self.last_message = "Correct!"
                        self.show_feedback(True)
                    else:
                        self.last_message = "Incorrect."
                        self.show_feedback(False)
                    self.selected_candidate = None
                    return

            self.selected_candidate = None
            self.last_message = "Selection cleared."

    def handle_key(self, key, down: bool):
        if key == pygame.K_LEFT:
            self.holding_left = down
        elif key == pygame.K_RIGHT:
            self.holding_right = down
        elif key == pygame.K_ESCAPE and down:
            self.selected_candidate = None
            self.last_message = "Selection cleared."
        elif key == pygame.K_m and down:
            # Return to menu anytime
            self.in_menu = True
            self.selected_candidate = None
            self.last_message = ""
            self.feedback_image = None

    def handle_wheel(self, y):
        scroll_step = 40
        if y > 0:
            self.timeline_scroll_x += scroll_step
        elif y < 0:
            self.timeline_scroll_x -= scroll_step
        self.clamp_scroll()

    async def run(self):
        """
        Async run loop — yields to the asyncio event loop each frame with
        `await asyncio.sleep(0)` which is required for pygbag/wasm environments.
        """
        running = True
        while running:
            # keep a target framerate cap like before
            self.clock.tick(60)

            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False

                # -------- MENU INPUT --------
                if self.in_menu:
                    if event.type == pygame.KEYDOWN:
                        if event.key == pygame.K_ESCAPE:
                            running = False
                        elif event.key == pygame.K_RETURN:
                            self.clamp_menu_values()
                            self._new_game(self.menu_num_players, self.menu_num_stages, self.menu_num_unknown)
                            self.in_menu = False

                        # Players
                        elif event.key == pygame.K_a:
                            self.menu_num_players -= 1
                            self.clamp_menu_values()
                        elif event.key == pygame.K_d:
                            self.menu_num_players += 1
                            self.clamp_menu_values()

                        # Stages
                        elif event.key == pygame.K_j:
                            self.menu_num_stages -= 1
                            self.clamp_menu_values()
                        elif event.key == pygame.K_l:
                            self.menu_num_stages += 1
                            self.clamp_menu_values()

                        # Unknown cards (U/O)
                        elif event.key == pygame.K_u:
                            self.menu_num_unknown -= 1
                            self.clamp_menu_values()
                        elif event.key == pygame.K_o:
                            self.menu_num_unknown += 1
                            self.clamp_menu_values()

                    elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                        mx, my = event.pos
                        if self.btn_players_minus.collidepoint((mx, my)):
                            self.menu_num_players -= 1
                            self.clamp_menu_values()
                        elif self.btn_players_plus.collidepoint((mx, my)):
                            self.menu_num_players += 1
                            self.clamp_menu_values()
                        elif self.btn_stages_minus.collidepoint((mx, my)):
                            self.menu_num_stages -= 1
                            self.clamp_menu_values()
                        elif self.btn_stages_plus.collidepoint((mx, my)):
                            self.menu_num_stages += 1
                            self.clamp_menu_values()
                        elif self.btn_unknown_minus.collidepoint((mx, my)):
                            self.menu_num_unknown -= 1
                            self.clamp_menu_values()
                        elif self.btn_unknown_plus.collidepoint((mx, my)):
                            self.menu_num_unknown += 1
                            self.clamp_menu_values()
                        elif self.btn_start.collidepoint((mx, my)):
                            self.clamp_menu_values()
                            self._new_game(self.menu_num_players, self.menu_num_stages, self.menu_num_unknown)
                            self.in_menu = False
                        elif self.btn_quit.collidepoint((mx, my)):
                            running = False

                    # Do not process game input while in menu
                    continue

                # -------- GAME INPUT --------
                if event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_F11:
                        pygame.display.toggle_fullscreen()
                        self._handle_fullscreen_toggle()
                    else:
                        self.handle_key(event.key, True)

                elif event.type == pygame.KEYUP:
                    self.handle_key(event.key, False)

                elif event.type == pygame.MOUSEWHEEL:
                    self.handle_wheel(event.y)

                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    self.handle_click(event.pos)

            # render frame
            self.render()

            # Yield to browser / event loop — essential for pygbag
            await asyncio.sleep(0)

        pygame.quit()


# ============== MAIN ==============

async def main():
    # Defaults shown on the menu
    n_default = 2
    s_default = 5
    u_default = 3  # default unknown cards

    # Load deck & create logic BEFORE entering the async loop so I/O happens up front
    deck = load_compound_deck_from_csv("boiling-point.csv")
    logic = GameLogic(num_players=n_default, num_stages=s_default, num_unknown_cards=u_default, deck=deck)
    ui = GameUI(logic, image_folder="images", csv_filename="boiling-point.csv")

    # Run the async loop (yields to the browser)
    await ui.run()

if __name__ == "__main__":
    # Use asyncio.run so the entrypoint is asynchronous (pygbag expects cooperative yielding)
    asyncio.run(main())
