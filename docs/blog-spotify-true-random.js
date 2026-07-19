{
  slug: "spotify-true-random",
  title: "Building Spotify True Random (when shuffle is not random)",
  date: "2026-06-19",
  category: "Built",
  icon: "fas fa-shuffle",
  excerpt:
    "I built a Spotify shuffle tool in a day and kept improving it with Cursor. Python CLI, Android app, and a fix for when shuffle repeats the same songs.",
  link: "https://github.com/basit3000/Spotify-True-Random",
  content: [
    "I noticed Spotify shuffle on my phone would repeat the same songs on big playlists, even when I skipped ahead. I wanted something that plays every track once before anything comes back.",
    "I had a working version in a day. A Python script that pulls a playlist from the Spotify API, shuffles it, turns Spotify's shuffle off, and plays it in that order. Cursor helped a lot with the boilerplate and iterating quickly, similar to how I have been building on this site.",
    "From there I kept adding to it. An Android app so I could start a shuffle from my phone, skip controls, and a timer for tracks where I only really want the first minute or so. Spotify's dev API had its own quirks in early 2026, so some of the later work was just making things reliable on large playlists.",
    "It is a small personal tool for my own library. The repo is open if you want to try it.",
  ],
}
