CODECS = {
    "h264": [
        {
            "name": "ultrafast_lossless",
            "extension": ".mp4",
            "ffmpeg_args": [
                "-c:v", "libx264",
                "-preset", "ultrafast",
                "-crf", "0",
                "-maxrate", "1000M",
                "-bufsize", "1000M",
            ]
        },
        {
            "name": "medium_crf18",
            "extension": ".mp4",
            "ffmpeg_args": [
                "-c:v", "libx264",
                "-preset", "medium",
                "-crf", "18",
            ]
        }
    ],

    "h265": [
        {
            "name": "ultrafast_crf10",
            "extension": ".mkv",
            "ffmpeg_args": [
                "-c:v", "libx265",
                "-preset", "ultrafast",
                "-crf", "10",
            ]
        }
    ],

    "vp9": [
        {
            "name": "realtime_crf6",
            "extension": ".webm",
            "ffmpeg_args": [
                "-c:v", "libvpx-vp9",
                "-crf", "6",
                "-b:v", "0",
                "-deadline", "realtime",
                "-cpu-used", "8",
                "-row-mt", "1",
                "-tile-columns", "2",
                "-lag-in-frames", "0",
                "-threads", "0",
            ]
        }
    ]
}