package com.basit.truerandom

data class PlaybackInfo(
    val trackUri: String,
    val trackName: String,
    val artistNames: String,
    val progressMs: Int,
    val durationMs: Int,
    val isPlaying: Boolean,
)
