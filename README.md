# Sermon Clips

A sermon video goes in. Out come two to five short vertical clips with subtitles and music, each with three questions for
small groups. You approve the moments before anything is cut.

It's a skill for [Claude Code](https://claude.com/claude-code): Claude reads the sermon, picks the moments and writes the
questions. Two small Python programs make the transcript and cut the video.

## What you need
- A Mac. Windows and Linux don't work, because Apple's own detection finds the preacher in the picture
- Claude Code with a Claude account that includes it
- A Gemini key from [Google AI Studio](https://aistudio.google.com/apikey) for the transcript. About $0.19 per hour of sermon,
  if your key is on the paid tier (December 2026)
- [Homebrew](https://brew.sh), to install ffmpeg

## Set it up once
1. Open the Terminal and install Apple's tools. If it says they are already installed, go on:
   ```
   xcode-select --install
   ```
2. Install ffmpeg. It has to be `ffmpeg-full`, the normal one can't write subtitles:
   ```
   brew install ffmpeg-full
   ```
3. Get this folder:
   ```
   git clone https://github.com/bendixschaefer/sermon-clips.git
   ```
4. Open the file for the key and add the line `GEMINI_API_KEY=your key`. Save and close it. Never put the key into this folder
   or into a chat:
   ```
   mkdir -p ~/.claude && touch ~/.claude/.env && open -e ~/.claude/.env
   ```
5. Check if everything is there:
   ```
   cd sermon-clips && python3 tools.py
   ```
6. Create a file `my-names.txt` in the folder with the names of your church and your preachers, one per line. Then they are
   spelled right in the subtitles.

## Use it
1. Put the sermon video into `videos/` and, if you like, one music file into `music/`.
2. Open the folder in Claude Code and type `/sermon-clips` with the name of the video. You can add what you want:
   - `/sermon-clips sunday.mp4`
   - `/sermon-clips sunday.mp4, 5 clips`
   - `/sermon-clips sunday.mp4, I remember something about a boat and something about forgiveness`
3. Claude shows you the moments with the exact words and the questions. Say yes, or swap something.
4. The clips and the questions are in `Finished/`. Save them, say "done", and Claude moves everything to the Trash.

It works in German and English. Other languages: the transcript may work, but the questions file only knows these two.

## Before you share clips
- **Ask the preacher and your church first.** People in the audience can be in the picture too.
- **The sound of the sermon goes to Google** for the transcript, and the text goes to Claude. Your church should know that.
- **Music needs a licence** for videos. A song you bought or stream doesn't come with one.
- **Read the picks critically.** Claude can pick a moment that sounds different without its context.

## Good to know
- Best is a video from close up with sound from the mixing desk.
- The sound cleaning was made for a phone at the back of the room. If a good recording sounds thin, change `VOICE_CLEAN` in
  `cut.py` to `"anull"`, that turns it off.
- Music too loud or quiet: change `MUSIC` in `cut.py`. -24 is quieter, -16 is louder.
- Shots from far away with several people on stage are the weak spot. Claude has to read the preacher's position off pictures
  there, which takes longer.
- Tested with three sermons so far. Expect rough edges.

## Licence
The code is under the MIT licence, see `LICENSE`. The font in `font/` is Nimbus Sans Bold by URW with its own licence, see
`font/LICENSE` and `font/COPYING`.
