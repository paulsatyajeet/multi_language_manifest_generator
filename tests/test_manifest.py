from app.manifest import audio_tracks, default_variants, safe_track_name

MANIFEST = """#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=1,AUDIO="program_audio"
video.m3u8
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="program_audio",LANGUAGE="hin",NAME="Hindi Stereo",DEFAULT=NO,URI="hin.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="program_audio",LANGUAGE="guj",NAME="Gujarati Surround",DEFAULT=NO,URI="guj6.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="program_audio",LANGUAGE="guj",NAME="Gujarati",DEFAULT=YES,URI="guj.m3u8"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="program_audio",LANGUAGE="hin",NAME="Hindi Surround",DEFAULT=NO,URI="hin6.m3u8"
#EXT-X-MEDIA:TYPE=SUBTITLES,LANGUAGE="eng",NAME="English",DEFAULT=YES,URI="eng.m3u8"
"""


def test_detects_audio_tracks_and_source_default() -> None:
    tracks = audio_tracks(MANIFEST)
    assert [track.name for track in tracks] == [
        "Hindi Stereo",
        "Gujarati Surround",
        "Gujarati",
        "Hindi Surround",
    ]
    assert [track.name for track in tracks if track.is_default] == ["Gujarati"]


def test_creates_one_variant_per_non_default_track() -> None:
    variants = default_variants(MANIFEST)
    assert [track.name for track, _ in variants] == [
        "Hindi Stereo",
        "Gujarati Surround",
        "Hindi Surround",
    ]
    for target, output in variants:
        output_tracks = audio_tracks(output)
        assert [track.name for track in output_tracks if track.is_default] == [target.name]
        assert 'TYPE=SUBTITLES,LANGUAGE="eng",NAME="English",DEFAULT=YES' in output


def test_safe_track_name_matches_required_filename_style() -> None:
    assert safe_track_name("Hindi Stereo") == "Hindi_Stereo"
