"""Optional synthetic fixture encoder for FFmpeg builds without libx264 or eq."""

from pathlib import Path


def encode_h264(command, run):
    import av

    out = Path(command[-1])
    args = command[:-1]
    crf = "23"
    for flag in ("-crf", "-c:v"):
        if flag in args:
            index = args.index(flag)
            if flag == "-crf":
                crf = args[index + 1]
            del args[index:index + 2]
    # Same 6 Hz luma modulation, expressed with the available geq filter.
    if "eq=brightness='0.25*sin(2*PI*6*t)':eval=frame" in args:
        args[args.index("-vf") + 1] = "geq=lum='clip(lum(X,Y)+64*sin(2*PI*6*T),0,255)':cb='cb(X,Y)':cr='cr(X,Y)'"
    raw = out.with_suffix(".nut")
    try:
        run([*args, "-c:v", "rawvideo", "-f", "nut", str(raw)])
        with av.open(str(raw)) as source, av.open(str(out), "w") as target:
            video = source.streams.video[0]
            stream = target.add_stream("libx264", rate=video.guessed_rate)
            stream.width, stream.height = video.width, video.height
            stream.pix_fmt = "yuv420p"
            stream.options = {"crf": crf, "threads": "2"}
            for frame in source.decode(video=0):
                target.mux(stream.encode(frame))
            target.mux(stream.encode())
    finally:
        raw.unlink(missing_ok=True)
