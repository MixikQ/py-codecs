import json
import subprocess
import time
import math
import threading
import psutil
from pathlib import Path

import pandas as pd
import plotly.express as px

from codecs_config import CODECS

# =========================
# INPUT SETTINGS
# =========================

INPUT_DIR = Path("input_yuv")
OUTPUT_DIR = Path("outputs")

ENCODED_DIR = OUTPUT_DIR / "encoded"
METRICS_DIR = OUTPUT_DIR / "metrics"
REPORTS_DIR = OUTPUT_DIR / "reports"
PLOTS_DIR = OUTPUT_DIR / "plots"
TELEMETRY_DIR = OUTPUT_DIR / "telemetry"
TELEMETRY_PLOTS_DIR = OUTPUT_DIR / "telemetry_plots"

WIDTH = 1920
HEIGHT = 1080
FPS = 60
PIX_FMT = "nv12"

for d in [
    ENCODED_DIR,
    METRICS_DIR,
    REPORTS_DIR,
    PLOTS_DIR,
    TELEMETRY_DIR,
    TELEMETRY_PLOTS_DIR
]:
    d.mkdir(parents=True, exist_ok=True)

# =========================
# HELPERS
# =========================


def run_command(command):
    print(" ".join(command))

    result = subprocess.run(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True
    )

    if result.returncode != 0:
        print(result.stderr)
        raise RuntimeError("Command failed")

    return result

def get_real_bitrate(file_path):
    command = [
        "ffprobe",

        "-v", "error",

        "-select_streams", "v:0",

        "-show_entries", "stream=bit_rate",

        "-of", "default=noprint_wrappers=1:nokey=1",

        str(file_path)
    ]

    try:
        result = subprocess.check_output(command).decode().strip()

        if result:
            return int(result) / 1_000_000

    except:
        pass

    # fallback
    size_bits = file_path.stat().st_size * 8

    duration = get_video_duration(file_path)

    return size_bits / duration / 1_000_000

def get_video_duration(file_path):
    command = [
        "ffprobe",

        "-v", "error",

        "-show_entries", "format=duration",

        "-of", "default=noprint_wrappers=1:nokey=1",

        str(file_path)
    ]

    result = subprocess.check_output(command).decode().strip()

    return float(result)

def get_total_frames(yuv_path):

    frame_size = WIDTH * HEIGHT * 1.5

    return int(yuv_path.stat().st_size / frame_size)

def create_reference_video(input_yuv):
    output_path = ENCODED_DIR / f"{input_yuv.stem}_reference.mp4"

    if output_path.exists():
        return output_path

    command = [
        "ffmpeg",

        "-f", "rawvideo",
        "-pix_fmt", PIX_FMT,
        "-s:v", f"{WIDTH}x{HEIGHT}",
        "-r", str(FPS),

        "-i", str(input_yuv),

        "-y",

        "-c:v", "libx264",
        "-preset", "veryslow",
        "-crf", "0",

        str(output_path)
    ]

    run_command(command)

    return output_path


def encode_video(input_yuv, codec_name, variation_name, cfg):

    output_name = (
        f"{input_yuv.stem}_"
        f"{codec_name}_"
        f"{variation_name}"
        f"{cfg['extension']}"
    )

    output_path = ENCODED_DIR / output_name

    command = [
        "ffmpeg",

        "-f", "rawvideo",

        "-pix_fmt", PIX_FMT,

        "-s:v", f"{WIDTH}x{HEIGHT}",

        "-r", str(FPS),

        "-readrate", "1",

        "-i", str(input_yuv),

        "-an",

        "-y"
    ]

    command.extend(cfg["ffmpeg_args"])

    command.append(str(output_path))

    print(" ".join(command))

    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True
    )

    telemetry_csv = (
        TELEMETRY_DIR /
        f"{input_yuv.stem}_{codec_name}_{variation_name}.csv"
    )

    telemetry_thread = threading.Thread(
        target=monitor_process,
        args=(process, telemetry_csv)
    )

    start = time.perf_counter()

    telemetry_thread.start()

    stdout, stderr = process.communicate()

    telemetry_thread.join()

    elapsed = time.perf_counter() - start

    if process.returncode != 0:

        print(stderr)

        raise RuntimeError("Encoding failed")

    telemetry_df = pd.read_csv(telemetry_csv)

    output_prefix = (
        f"{input_yuv.stem}_{codec_name}_{variation_name}"
    )

    total_frames = get_total_frames(input_yuv)

    encoding_fps = total_frames / elapsed

    avg_cpu = telemetry_df[
        "normalized_cpu_percent"
    ].mean()

    peak_cpu = telemetry_df[
        "normalized_cpu_percent"
    ].max()

    avg_mem = telemetry_df[
        "memory_mb"
    ].mean()

    peak_mem = telemetry_df[
        "memory_mb"
    ].max()

    return {
        "output_path": output_path,

        "encoding_time_sec": elapsed,

        "encoding_fps": encoding_fps,

        "avg_cpu_percent": avg_cpu,

        "peak_cpu_percent": peak_cpu,

        "avg_memory_mb": avg_mem,

        "peak_memory_mb": peak_mem
    }

def run_quality_metrics(reference_video, distorted_video, output_json):
    command = [
        "ffmpeg-quality-metrics",

        str(distorted_video),
        str(reference_video),

        "-m",
        "psnr",
        "ssim",
        "vmaf",

        "-o",
        str(output_json),

        "-of",
        "json"
    ]

    run_command(command)

def extract_metrics(metrics_json_path):

    with open(metrics_json_path, "r") as f:
        data = json.load(f)

    result = {
        "psnr_avg": None,
        "ssim_avg": None,
        "vmaf_avg": None
    }

    # =========================
    # PSNR
    # =========================

    if "psnr" in data and data["psnr"]:

        values = []

        for frame in data["psnr"]:

            value = frame.get("psnr_avg")

            if value is None:
                value = frame.get("avg_psnr")

            value = safe_metric(value)

            if value is not None:
                values.append(value)

        if values:
            result["psnr_avg"] = sum(values) / len(values)

    # =========================
    # SSIM
    # =========================

    if "ssim" in data and data["ssim"]:

        values = []

        for frame in data["ssim"]:

            value = frame.get("ssim_y")

            value = safe_metric(value)

            if value is not None:
                values.append(value)

        if values:
            result["ssim_avg"] = sum(values) / len(values)

    # =========================
    # VMAF
    # =========================

    if "vmaf" in data and data["vmaf"]:

        values = []

        for frame in data["vmaf"]:

            value = frame.get("vmaf")

            if value is None:
                value = frame.get("vmaf_score")

            value = safe_metric(value)

            if value is not None:
                values.append(value)

        if values:
            result["vmaf_avg"] = sum(values) / len(values)

    return result

def safe_metric(value):

    if value is None:
        return None

    if isinstance(value, str):

        if value.lower() in ["inf", "infinity", "nan"]:
            return None

    if isinstance(value, (int, float)):

        if math.isinf(value):
            return None

        if math.isnan(value):
            return None

    return value

# =========================
# TELEMETRY
# =========================

def monitor_process(process, output_csv, sample_interval=0.1):

    proc = psutil.Process(process.pid)

    samples = []

    start_time = time.perf_counter()

    physical_cores = psutil.cpu_count(logical=False)

    proc.cpu_percent(interval=None)

    while process.poll() is None:

        now = time.perf_counter() - start_time

        try:

            cpu_percent = proc.cpu_percent(interval=None)

            normalized_cpu = min(cpu_percent / physical_cores, 100.0)

            mem_mb = (
                proc.memory_info().rss /
                (1024 * 1024)
            )

            per_core = psutil.cpu_percent(
                interval=None,
                percpu=True
            )

            sample = {
                "time_sec": now,

                "process_cpu_percent": cpu_percent,

                "normalized_cpu_percent": normalized_cpu,

                "memory_mb": mem_mb,
            }

            for i, value in enumerate(per_core):
                sample[f"cpu_core_{i}"] = value

            samples.append(sample)

        except psutil.NoSuchProcess:
            break

        time.sleep(sample_interval)

    df = pd.DataFrame(samples)

    df.to_csv(output_csv, index=False)

    return df


# =========================
# SUMMARY TELEMETRY PLOTS
# =========================

def create_summary_plots(results_df):
    summary_df = (
        results_df
        .groupby(
            ["codec", "variation"],
            as_index=False
        )
        .mean(numeric_only=True)
    )
    # =====================================================
    # AVG CPU
    # =====================================================

    fig = px.bar(
        summary_df,

        x="variation",

        y="avg_cpu_percent",

        color="codec",

        barmode="group",

        title="Average CPU Usage by Codec"
    )

    fig.write_html(
        PLOTS_DIR / "avg_cpu_by_codec.html"
    )

    # =====================================================
    # PEAK CPU
    # =====================================================

    fig = px.bar(
        summary_df,

        x="variation",

        y="peak_cpu_percent",

        color="codec",

        barmode="group",

        title="Peak CPU Usage by Codec"
    )

    fig.write_html(
        PLOTS_DIR / "peak_cpu_by_codec.html"
    )

    # =====================================================
    # AVG MEMORY
    # =====================================================

    fig = px.bar(
        summary_df,

        x="variation",

        y="avg_memory_mb",

        color="codec",

        barmode="group",

        title="Average Memory Usage"
    )

    fig.write_html(
        PLOTS_DIR / "avg_memory_by_codec.html"
    )

    # =====================================================
    # BITRATE VS VMAF
    # =====================================================

    fig = px.scatter(
        results_df,

        x="bitrate_mbps",

        y="vmaf_avg",

        color="codec",

        symbol="variation",

        hover_data=[
            "video",
            "avg_cpu_percent",
            "avg_memory_mb"
        ],

        title="Bitrate vs VMAF"
    )

    fig.write_html(
        PLOTS_DIR / "bitrate_vs_vmaf.html"
    )

    # =====================================================
    # CPU VS VMAF
    # =====================================================

    fig = px.scatter(
        results_df,

        x="avg_cpu_percent",

        y="vmaf_avg",

        color="codec",

        symbol="variation",

        hover_data=[
            "bitrate_mbps",
            "video"
        ],

        title="CPU Usage vs VMAF"
    )

    fig.write_html(
        PLOTS_DIR / "cpu_vs_vmaf.html"
    )

    # =====================================================
    # MEMORY VS VMAF
    # =====================================================

    fig = px.scatter(
        results_df,

        x="avg_memory_mb",

        y="vmaf_avg",

        color="codec",

        symbol="variation",

        hover_data=[
            "bitrate_mbps",
            "avg_cpu_percent"
        ],

        title="Memory Usage vs VMAF"
    )

    fig.write_html(
        PLOTS_DIR / "memory_vs_vmaf.html"
    )

    # =====================================================
    # PSNR VS BITRATE
    # =====================================================

    fig = px.scatter(
        results_df,

        x="bitrate_mbps",

        y="psnr_avg",

        color="codec",

        symbol="variation",

        hover_data=[
            "vmaf_avg",
            "avg_cpu_percent"
        ],

        title="PSNR vs Bitrate"
    )

    fig.write_html(
        PLOTS_DIR / "psnr_vs_bitrate.html"
    )

    # =====================================================
    # SSIM VS BITRATE
    # =====================================================

    fig = px.scatter(
        results_df,

        x="bitrate_mbps",

        y="ssim_avg",

        color="codec",

        symbol="variation",

        hover_data=[
            "vmaf_avg",
            "avg_cpu_percent"
        ],

        title="SSIM vs Bitrate"
    )

    fig.write_html(
        PLOTS_DIR / "ssim_vs_bitrate.html"
    )

# =========================
# MAIN LOOP
# =========================
results = []

for yuv_file in INPUT_DIR.glob("*.yuv"):

    print(f"\n=== PROCESSING {yuv_file.name} ===")

    # create reference once
    reference_video = create_reference_video(yuv_file)

    for codec_name, variations in CODECS.items():

        for cfg in variations:

            variation_name = cfg["name"]

            print(f"\n--- {codec_name} | {variation_name} ---")

            # ENCODE
            encode_stats = encode_video(
                yuv_file,
                codec_name,
                variation_name,
                cfg
            )

            encoded_path = encode_stats["output_path"]
            elapsed = encode_stats["encoding_time_sec"]
            encoding_fps = encode_stats["encoding_fps"]

            # REAL BITRATE
            bitrate = get_real_bitrate(encoded_path)

            # METRICS FILE
            metrics_json = (
                METRICS_DIR /
                f"{yuv_file.stem}_{codec_name}_{variation_name}.json"
            )

            # RUN METRICS
            run_quality_metrics(
                reference_video,
                encoded_path,
                metrics_json
            )

            # EXTRACT METRICS
            metrics = extract_metrics(metrics_json)

            # SAVE RESULT
            results.append({

                "video": yuv_file.stem,

                "codec": codec_name,

                "variation": variation_name,

                "bitrate_mbps": bitrate,

                **metrics,

                **encode_stats
            })
            
# =========================
# SAVE CSV
# =========================

results_df = pd.DataFrame(results)

csv_path = REPORTS_DIR / "benchmark_results.csv"
results_df.to_csv(csv_path, index=False)

create_summary_plots(results_df)

print(f"Saved CSV: {csv_path}")

# =========================
# PLOTS
# =========================

# # PERFORMANCE
# fig_perf = px.bar(
#     results_df,
#     x="codec",
#     y="encoding_time_sec",
#     color="variation",
#     barmode="group",
#     title="Encoding Performance"
# )

# fig_perf.write_html(PLOTS_DIR / "performance.html")

# QUALITY BY CODEC
fig_quality = px.scatter(
    results_df,
    x="bitrate_mbps",
    y="vmaf_avg",
    color="codec",
    symbol="variation",
    hover_data=["video"],
    title="VMAF vs Bitrate"
)

fig_quality.write_html(PLOTS_DIR / "vmaf_vs_bitrate.html")

# PSNR
fig_psnr = px.scatter(
    results_df,
    x="bitrate_mbps",
    y="psnr_avg",
    color="codec",
    symbol="variation",
    title="PSNR vs Bitrate"
)

fig_psnr.write_html(PLOTS_DIR / "psnr_vs_bitrate.html")

# SSIM
fig_ssim = px.scatter(
    results_df,
    x="bitrate_mbps",
    y="ssim_avg",
    color="codec",
    symbol="variation",
    title="SSIM vs Bitrate"
)

fig_ssim.write_html(PLOTS_DIR / "ssim_vs_bitrate.html")

print("All done.")
