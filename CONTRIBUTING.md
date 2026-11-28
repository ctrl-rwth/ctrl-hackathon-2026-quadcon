# How we work with Git (5 people, 1 weekend)

## Who owns what

One folder per part, so two people almost never edit the same file:

| Folder | Owner |
|---|---|
| `protocol/` | ladder protocol (Java): JSON → PDF/CSV/Telegram |
| `ros2_ws/src/motion_guard/` | safety of the robot's motion |
| `ros2_ws/src/<your_package>/` | navigation, ladder detection: create your own ROS 2 package here |
| `docs/INTERFACES.md` | shared: topic names between parts. Change it only via a pull request |

## The loop (every feature, every time)

```bash
# 1. Start from the latest main
git checkout main
git pull

# 2. One branch per feature: feature/<what>
git checkout -b feature/ladder-detector

# 3. Work, then commit small steps with a clear message
git status                          # check what changed: no build/, no .env, no rosbags
git add ros2_ws/src/ladder_detector
git commit -m "Ladder detector: publish /safety/person_detected"

# 4. Push your branch (first time with -u)
git push -u origin feature/ladder-detector

# 5. On GitHub: "Compare & pull request" -> base: main. Ask one teammate to look at it.
# 6. Merge on GitHub ("Squash and merge"), then delete the branch.
```

## Keeping your branch up to date

When `main` moved on while you were working:

```bash
git checkout main && git pull
git checkout feature/ladder-detector
git merge main                      # conflicts? fix the files, then: git add <file> && git commit
```

## Before testing on the real robot

1. Everything that should run is merged into `main`.
2. On the robot laptop: `git checkout main && git pull`, build, run the tests.
3. When a version worked on the robot, tag it, so we can always come back to it for the demo:
   ```bash
   git tag demo-ok-1 && git push origin demo-ok-1
   ```

## Never commit

- API keys, Telegram tokens, `.env` files (see `.gitignore`)
- `build/`, `install/`, `log/` folders, rosbags (`*.db3`, `*.mcap`), large videos
- Code that does not build: run the tests first

## Commit messages

Short, in English, say *what* and *why*: `Guard: stop when the lidar goes silent`.
