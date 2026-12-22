// Music and sound effects, switched per segment style.
import { gameAt, SUB, TILE, type GameEvent, type GameState } from "../core/index.ts";

const musicTracks = {
  smb1: new Audio(new URL("./sounds/SMB1_Ground_Theme.mp3", import.meta.url).href),
  smb3: new Audio(new URL("./sounds/SMB3_GrassLand.mp3", import.meta.url).href),
  underground: new Audio(new URL("./sounds/SMB1_Underground_Theme.mp3", import.meta.url).href),
} as const;
type MusicTrack = keyof typeof musicTracks;

for (const track of Object.values(musicTracks)) {
  track.loop = true;
  track.preload = "none";
  track.addEventListener("error", () => console.error("Could not load background music.", track.src));
}

const soundUrls = {
  jump: new URL("./sounds/SMB1/SE_MarioUSA_Jump.wav", import.meta.url).href,
  blockBump: new URL("./sounds/SMB1/SE_marioland_blockhit.wav", import.meta.url).href,
  blockBreak: new URL("./sounds/SMB1/smb_breakblock.wav", import.meta.url).href,
  death: new URL("./sounds/SMB1/SE_marioland_damage.wav", import.meta.url).href,
  powerup: new URL("./sounds/SMB1/SE_marioland_powerup.wav", import.meta.url).href,
  coin: new URL("./sounds/SMB1/SE_LinkChargeEnd2.wav", import.meta.url).href,
  enemyDefeat: new URL("./sounds/SMB1/SE_LinkPowerDown.wav", import.meta.url).href,
  levelComplete: new URL("./sounds/SMB1/SE_LinkPowerUp.wav", import.meta.url).href,
} as const;

let audioInitialized = false;
let musicStarted = false;
let musicStartPending = false;
let musicRequestId = 0;
let currentTrack: MusicTrack = "smb1";

function startMusic(): void {
  if (musicStarted || musicStartPending) return;
  const music = musicTracks[currentTrack];
  music.preload = "auto";
  const requestId = ++musicRequestId;
  musicStartPending = true;
  void music.play().then(() => {
    if (requestId !== musicRequestId) return;
    musicStarted = true;
    musicStartPending = false;
  }).catch((error: unknown) => {
    if (requestId !== musicRequestId) return;
    musicStartPending = false;
    if (error instanceof Error && error.name === "NotAllowedError") return;
    console.error("Could not start background music.", error);
  });
}

function stopMusic(): void {
  musicRequestId++;
  const music = musicTracks[currentTrack];
  music.pause();
  music.currentTime = 0;
  musicStarted = false;
  musicStartPending = false;
}

function trackFor(state: GameState): MusicTrack {
  if (state.area === "cave" || state.level.type === "caves") return "underground";

  const playerCenterX = state.player.x / SUB + state.player.w / 2;
  return gameAt(state.level, state.area, playerCenterX / TILE) === "smb3" ? "smb3" : "smb1";
}

export function updateMusic(state: GameState): void {
  const nextTrack = trackFor(state);
  if (nextTrack === currentTrack) return;

  const wasPlaying = musicStarted || musicStartPending;
  stopMusic();
  currentTrack = nextTrack;
  if (wasPlaying) startMusic();
}

export function initAudio(): void {
  if (audioInitialized) return;
  audioInitialized = true;
  window.addEventListener("pointerdown", startMusic);
  window.addEventListener("keydown", startMusic);
}

function play(name: keyof typeof soundUrls): void {
  const audio = new Audio(soundUrls[name]);
  audio.preload = "auto";
  void audio.play().catch((error: unknown) => {
    if (error instanceof Error && error.name === "NotAllowedError") return;
    console.error(`Could not play sound "${name}".`, error);
  });
}

export function playSounds(events: GameEvent[]): void {
  for (const event of events) {
    switch (event.type) {
      case "blockBump":
        play("blockBump");
        break;
      case "blockBreak":
        play("blockBreak");
        break;
      case "coinPop":
      case "coinCollect":
        play("coin");
        break;
      case "jump":
        play("jump");
        break;
      case "death":
        stopMusic();
        play("death");
        break;
      case "levelComplete":
        stopMusic();
        play("levelComplete");
        break;
      case "enemyDefeat":
        play("enemyDefeat");
        break;
      case "powerup":
        play("powerup");
        break;
    }
  }
}
