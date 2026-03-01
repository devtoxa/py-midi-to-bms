import os
from pydub import AudioSegment
import pretty_midi

# 1. 경로 설정
WAV_DIR = "source/wav"
MIDI_DIR = "source/midi"
OUTPUT_DIR = os.path.join("output", "combined")


def int_to_36(n):
    """BMS용 36진수 변환 (01~ZZ)"""
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    if n > 1295:
        return "ZZ"
    return chars[(n // 36) % 36] + chars[n % 36]


def process_combined_bms():
    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)

    midi_files = [f for f in os.listdir(
        MIDI_DIR) if f.lower().endswith(('.mid', '.midi'))]
    if not midi_files:
        print("MIDI 파일이 없습니다.")
        return

    all_notes = []  # (시작시간, wav_id)
    wav_definitions = []
    global_note_counter = 1  # WAVXX 등록용 카운터

    # 대표 BPM 설정 (첫 번째 미디 파일 기준)
    try:
        first_midi_path = os.path.join(MIDI_DIR, midi_files[0])
        first_midi = pretty_midi.PrettyMIDI(first_midi_path)
        bpm = first_midi.get_tempo_changes()[1][0]
    except:
        bpm = 120.0

    print(f"통합 작업 시작... (기준 BPM: {bpm})")

    # 2. 모든 MIDI 및 WAV 순회하며 키음 추출
    for m_file in midi_files:
        base_name = os.path.splitext(m_file)[0]  # 예: pn1
        w_file = base_name + ".wav"

        wav_path = os.path.join(WAV_DIR, w_file)
        midi_path = os.path.join(MIDI_DIR, m_file)

        if not os.path.exists(wav_path):
            print(f"경고: {w_file}이 없어 {m_file}은 건너뜁니다.")
            continue

        audio = AudioSegment.from_wav(wav_path)
        midi_data = pretty_midi.PrettyMIDI(midi_path)

        local_idx = 1  # 파일별 순번 (pn1-1, pn1-2...)

        for instrument in midi_data.instruments:
            # 시간 순서대로 노트를 처리하기 위해 정렬
            notes = sorted(instrument.notes, key=lambda x: x.start)
            for note in notes:
                if global_note_counter > 1295:
                    break

                # 1. 키음 자르기
                start_ms, end_ms = note.start * 1000, note.end * 1000
                extract = audio[start_ms:end_ms]

                # 2. 파일명 지정 (요청하신 형식: 파일명-순번.wav)
                wave_name = f"{base_name}-{local_idx}.wav"
                extract.export(os.path.join(
                    OUTPUT_DIR, wave_name), format="wav")

                # 3. BMS 정의용 ID 발급 (36진수 01~ZZ)
                wav_id = int_to_36(global_note_counter)
                wav_definitions.append(f"#WAV{wav_id} {wave_name}")

                # 4. 전체 타임라인 노트 정보 저장
                all_notes.append((note.start, wav_id))

                local_idx += 1
                global_note_counter += 1

    # 3. 모든 노트를 시간순 정렬 후 마디 배치
    all_notes.sort()
    measure_data = {}
    seconds_per_measure = (60.0 / bpm) * 4
    resolution = 192

    for start_time, wav_id in all_notes:
        measure_num = int(start_time / seconds_per_measure)
        rel_pos = (start_time % seconds_per_measure) / seconds_per_measure

        if measure_num not in measure_data:
            measure_data[measure_num] = []
        measure_data[measure_num].append((rel_pos, wav_id))

    # 4. 단일 BMS 파일 생성
    bms_content = [
        f"#TITLE Combined_Project",
        f"#PLAYER 1",
        f"#BPM {bpm:.2f}",
        ""
    ]
    bms_content.extend(wav_definitions)
    bms_content.append("")

    for m in sorted(measure_data.keys()):
        # 같은 마디 내에서도 시간순 정렬
        for rel_pos, wav_id in sorted(measure_data[m]):
            pos_index = int(round(rel_pos * resolution))
            data_seq = ["00"] * (resolution + 1)
            data_seq[pos_index] = wav_id
            bms_content.append(f"#{m:03d}01:{''.join(data_seq)}")

    # 파일 저장 (CP949 인코딩으로 호환성 확보)
    with open(os.path.join(OUTPUT_DIR, "combined.bms"), "w", encoding="cp949") as f:
        f.write("\n".join(bms_content))

    print(f"완료! 'output/combined' 폴더를 확인하세요.")
    print(f"생성된 키음 개수: {global_note_counter - 1}개")


if __name__ == "__main__":
    process_combined_bms()
