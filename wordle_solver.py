#!/usr/bin/env python3
"""
Wordle Solver Bot — for the Votee coding test
================================================

Connects to the Wordle-like puzzle API at https://wordle.votee.dev:8000
and automatically guesses 5-letter words.

API endpoints (from the live OpenAPI spec)
------------------------------------------
GET /daily          guess against the daily puzzle
                    query: guess (required), size (optional, default 5)
GET /random         guess against a random word  ← used for this test
                    query: guess (required), size (optional, default 5),
                           seed (optional int; pin the secret so every
                           guess in a game hits the same word)
GET /word/{word}    guess against a known target (path param = answer)
                    query: guess (required)

Each returns a list of {slot, guess, result} where result is one of
absent / present / correct.

Algorithm
---------
1. Fixed, information-rich opening guess (precomputed once, offline —
   this is the standard optimal-first-guess trick used by most Wordle
   solvers, since the first guess never depends on any feedback).
2. After every guess, filter the candidate word list to only the words
   that are *consistent* with every piece of feedback received so far.
   Consistency is checked with a duplicate-letter-aware feedback
   simulator (`score_guess`) — this matters because a naive
   "letter in word / letter in right place" check gets doubled letters
   wrong (e.g. guessing "SPEED" against the answer "ERASE").
3. Pick the next guess by maximizing *expected information gain*
   (Shannon entropy) over the possible feedback patterns, evaluated
   against the current candidate pool. This is the same idea used in
   3Blue1Brown's "Solving Wordle using information theory" video and
   in most competitive Wordle-solver implementations.

Credits
-------
- Guessing strategy: entropy / information-gain approach popularized by
  3Blue1Brown's "Solving Wordle using information theory".
- Word list: bundled from the offline `english-words` PyPI package
  (Project Gutenberg's Webster's Second International word list),
  filtered down to 5-letter entries.
"""

import argparse
import math
import random
import sys
import time
from collections import Counter
from pathlib import Path
from typing import List, Optional, Tuple

import requests

WORD_LIST_PATH = Path(__file__).parent / "words5.txt"

# A handful of high-information openers (common-letter, high-vowel,
# no repeated letters). The first guess never depends on feedback, so
# there's no point recomputing it — just pick one of these.
GOOD_OPENERS = ["CRANE", "SLATE", "ADIEU", "AUDIO", "RAISE", "STARE", "ROATE"]


def load_word_list(path: Path = WORD_LIST_PATH) -> List[str]:
    words = [w.strip().upper() for w in path.read_text().splitlines() if w.strip()]
    return [w for w in words if len(w) == 5 and w.isalpha()]


def score_guess(guess: str, answer: str) -> Tuple[str, ...]:
    """
    Simulate the feedback Wordle would give for `guess` against
    `answer`, handling duplicate letters correctly (the standard
    two-pass algorithm: correct positions first, then present/absent
    from what letters remain).

    Returns a tuple of 'correct' / 'present' / 'absent' per position —
    matching the Votee API's ResultKind enum.
    """
    result = ["absent"] * 5
    answer_letters = list(answer)

    # Pass 1: correct positions
    for i in range(5):
        if guess[i] == answer_letters[i]:
            result[i] = "correct"
            answer_letters[i] = None  # consume this letter

    # Pass 2: present but misplaced
    for i in range(5):
        if result[i] == "correct":
            continue
        if guess[i] in answer_letters:
            result[i] = "present"
            answer_letters[answer_letters.index(guess[i])] = None

    return tuple(result)


def filter_candidates(
    candidates: List[str], guess: str, feedback: Tuple[str, ...]
) -> List[str]:
    """Keep only candidates consistent with the feedback observed for `guess`."""
    return [w for w in candidates if score_guess(guess, w) == feedback]


def entropy_of_guess(guess: str, candidates: List[str]) -> float:
    """
    Expected information gain (bits) from guessing `guess`, measured
    over the current candidate pool: -sum(p * log2(p)) across the
    distribution of feedback patterns that guess would produce.
    """
    pattern_counts = Counter(score_guess(guess, ans) for ans in candidates)
    total = len(candidates)
    return -sum(
        (count / total) * math.log2(count / total) for count in pattern_counts.values()
    )


def pick_best_guess(
    candidates: List[str], full_word_list: List[str], sample_size: int = 250
) -> str:
    """
    Choose the next guess by maximizing entropy over the candidate pool.

    For speed, the *guesses we evaluate* are sampled from the full word
    list (capped at `sample_size`) rather than exhaustively trying every
    word — this keeps things fast even with a ~10k-word dictionary,
    while candidate filtering itself always uses the full remaining
    pool. If the candidate pool is already small, just evaluate all of
    it directly (also lets the bot guess the answer outright once few
    options remain).
    """
    if len(candidates) <= 2:
        return candidates[0]

    if len(candidates) <= sample_size:
        guess_pool = candidates
    else:
        # Bias the sample towards actual candidates (so we have a shot
        # at guessing the answer outright) plus a random sample of the
        # full dictionary (for pure information gain).
        guess_pool = list(candidates)
        extra = random.sample(full_word_list, min(sample_size, len(full_word_list)))
        guess_pool = list(set(guess_pool) | set(extra))

    best_word, best_score = None, -1.0
    for word in guess_pool:
        score = entropy_of_guess(word, candidates)
        if score > best_score:
            best_word, best_score = word, score
    return best_word


class WordleAPI:
    """Client for GET /daily, GET /random, and GET /word/{word}."""

    def __init__(
        self,
        base_url: str = "https://wordle.votee.dev:8000",
        word_length: int = 5,
        mode: str = "random",
        seed: Optional[int] = None,
        target_word: Optional[str] = None,
    ):
        if mode not in {"random", "daily", "word"}:
            raise ValueError(f"unknown mode: {mode}")
        if mode == "word" and not target_word:
            raise ValueError("target_word is required for mode='word'")
        self.base_url = base_url.rstrip("/")
        self.word_length = word_length
        self.mode = mode
        self.seed = seed
        self.target_word = target_word.lower() if target_word else None
        self.session = requests.Session()

    def guess(self, word: str) -> Tuple[str, ...]:
        """
        Submit a guess and return feedback as a tuple of
        'correct' / 'present' / 'absent', one per letter.
        """
        url, params = self._request_for(word)
        resp = self.session.get(url, params=params, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        # [{"slot": 0, "guess": "c", "result": "absent"}, ...]
        data_sorted = sorted(data, key=lambda item: item["slot"])
        return tuple(item["result"] for item in data_sorted)

    def _request_for(self, word: str) -> Tuple[str, dict]:
        guess = word.lower()
        if self.mode == "daily":
            return f"{self.base_url}/daily", {"guess": guess, "size": self.word_length}
        if self.mode == "word":
            return f"{self.base_url}/word/{self.target_word}", {"guess": guess}
        params = {"guess": guess, "size": self.word_length}
        if self.seed is not None:
            params["seed"] = self.seed
        return f"{self.base_url}/random", params


def solve(
    api: WordleAPI,
    word_list: List[str],
    max_guesses: int = 6,
    verbose: bool = True,
) -> Optional[str]:
    """Play one full game against the live API. Returns the winning word, or None."""
    candidates = list(word_list)
    guess = random.choice(GOOD_OPENERS)

    for attempt in range(1, max_guesses + 1):
        if verbose:
            print(f"Attempt {attempt}: guessing '{guess}'  ({len(candidates)} candidates left)")

        feedback = api.guess(guess)

        if verbose:
            print(f"  Feedback: {feedback}")

        if all(r == "correct" for r in feedback):
            if verbose:
                print(f"Solved in {attempt} guesses: {guess}")
            return guess

        candidates = filter_candidates(candidates, guess, feedback)
        if not candidates:
            if verbose:
                print("No candidates left — word list may be missing the answer.")
            return None

        guess = pick_best_guess(candidates, word_list)

    if verbose:
        print(f"Out of guesses. Last candidate pool size: {len(candidates)}")
    return None


def main():
    parser = argparse.ArgumentParser(description="Wordle solver bot for the Votee API")
    parser.add_argument("--base-url", default="https://wordle.votee.dev:8000")
    parser.add_argument(
        "--mode",
        choices=["random", "daily", "word"],
        default="random",
        help="API endpoint to play: /random (default, used for the test), /daily, or /word/{word}",
    )
    parser.add_argument(
        "--seed",
        type=int,
        help="Pin GET /random to the same secret word across guesses (and games, if set)",
    )
    parser.add_argument(
        "--word",
        dest="target_word",
        help="Known answer for GET /word/{word} (required when --mode word)",
    )
    parser.add_argument("--size", type=int, default=5, help="word length for /daily and /random")
    parser.add_argument("--games", type=int, default=1, help="number of games to play")
    parser.add_argument("--max-guesses", type=int, default=6)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    if args.mode == "word" and not args.target_word:
        parser.error("--word is required when --mode word")
    if args.mode != "word" and args.target_word:
        parser.error("--word is only valid with --mode word")
    if args.mode != "random" and args.seed is not None:
        parser.error("--seed is only valid with --mode random")

    word_list = load_word_list()
    api = WordleAPI(
        base_url=args.base_url,
        word_length=args.size,
        mode=args.mode,
        seed=args.seed,
        target_word=args.target_word,
    )

    wins = 0
    for game_num in range(1, args.games + 1):
        if args.mode == "random" and args.seed is None:
            api.seed = random.randrange(2**31)
        if not args.quiet:
            extra = ""
            if args.mode == "random":
                extra = f"  (seed={api.seed})"
            elif args.mode == "word":
                extra = f"  (target={api.target_word})"
            print(f"\n=== Game {game_num}/{args.games} [{args.mode}]{extra} ===")
        try:
            result = solve(api, word_list, max_guesses=args.max_guesses, verbose=not args.quiet)
        except requests.RequestException as e:
            print(f"API error: {e}", file=sys.stderr)
            continue
        if result:
            wins += 1
        time.sleep(0.3)  # be polite to the API between games

    if args.games > 1:
        print(f"\nWin rate: {wins}/{args.games} ({wins / args.games:.0%})")


if __name__ == "__main__":
    main()
