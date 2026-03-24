import os
from pydub import AudioSegment
import pretty_midi

# 1. 경로 설정 (원본 파일 위치 및 출력 경로)
WAV_DIR = "source/wav"
MIDI_DIR = "source/midi"
OUTPUT_DIR = os.path.join("output", "combined")

# 잔향을 위해 노트 종료 후 추가로 추출할 시간 (밀리초)
# 악기 특성에 따라 2000~3000ms 정도가 적당합니다.
RELEASE_TIME_MS = 2000 

def int_to_36(n):
    """BMS용 36진수 변환 (01~ZZ, 최대 1295개 슬롯)"""
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    if n > 1295:
        return "ZZ"
    return chars[(n // 36) % 36] + chars[n % 36]

def process_combined_bms():
    # 출력 폴더가 없으면 생성
    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)

    # MIDI 파일 목록 가져오기
    midi_files = [f for f in os.listdir(MIDI_DIR) if f.lower().endswith(('.mid', '.midi'))]
    if not midi_files:
        print("MIDI 파일이 없습니다. source/midi 폴더를 확인하세요.")
        return

    all_notes = []         # (시작시간, wav_id) 저장용 타임라인 데이터
    wav_definitions = []   # #WAVXX 정의문 저장용
    global_note_counter = 1 # 전체 키음 카운터 (36진수 ID 생성용)
    
    # --- MIDI 속성 기반 중복 관리 캐시 ---
    # 구조: { (파일명, 음정, 길이, 벨로시티): (wav_id, wave_filename) }
    midi_note_cache = {}

    # 기준 BPM 설정 (첫 번째 MIDI 파일의 첫 번째 템포 정보를 사용)
    try:
        first_midi_path = os.path.join(MIDI_DIR, midi_files[0])
        first_midi = pretty_midi.PrettyMIDI(first_midi_path)
        bpm = first_midi.get_tempo_changes()[1][0]
    except Exception:
        bpm = 120.0

    print(f"작업을 시작합니다... (기준 BPM: {bpm:.2f})")

    for m_file in midi_files:
        base_name = os.path.splitext(m_file)[0]
        wav_path = os.path.join(WAV_DIR, base_name + ".wav")
        midi_path = os.path.join(MIDI_DIR, m_file)

        if not os.path.exists(wav_path):
            print(f"경고: {wav_path} 파일을 찾을 수 없어 건너뜁니다.")
            continue

        # 오디오 및 미디 데이터 로드
        audio = AudioSegment.from_wav(wav_path)
        audio_duration_ms = len(audio) # 원본 오디오 전체 길이
        
        midi_data = pretty_midi.PrettyMIDI(midi_path)

        local_idx = 1 # 각 파일별 추출 순번 (파일명-001 형식용)

        for instrument in midi_data.instruments:
            # 시간 순서대로 노트 정렬
            notes = sorted(instrument.notes, key=lambda x: x.start)
            
            for note in notes:
                # MIDI 노트의 고유 속성 추출 (밀리초 단위 길이)
                duration_ms = int(round((note.end - note.start) * 1000))
                note_key = (base_name, note.pitch, duration_ms, note.velocity)

                # 캐시 확인: 동일한 소리가 이미 추출되었는지 확인
                if note_key in midi_note_cache:
                    wav_id, _ = midi_note_cache[note_key]
                else:
                    if global_note_counter > 1295:
                        print("BMS ID 한도(1295개)를 초과했습니다!")
                        break

                    start_ms = int(note.start * 1000)
                    # 잔향을 살리기 위해 노트 종료 시점(note.end)에 RELEASE_TIME_MS를 더함
                    end_ms = int(note.end * 1000) + RELEASE_TIME_MS
                    
                    # 원본 오디오 파일 길이를 초과하지 않도록 제한
                    if end_ms > audio_duration_ms:
                        end_ms = audio_duration_ms
                    
                    # 오디오 추출
                    extract = audio[start_ms:end_ms]
                    
                    # 추출된 오디오 끝부분에 300ms 페이드 아웃을 적용하여 자연스럽게 종료
                    if len(extract) > 300:
                        extract = extract.fade_out(300)
                    elif len(extract) > 50:
                        extract = extract.fade_out(50)

                    # 파일 저장 설정: "파일명-001.wav" 형식
                    wav_id = int_to_36(global_note_counter)
                    wave_filename = f"{base_name}-{local_idx:03d}.wav"
                    save_path = os.path.join(OUTPUT_DIR, wave_filename)
                    
                    extract.export(save_path, format="wav")

                    # 정의문 및 캐시 등록
                    wav_definitions.append(f"#WAV{wav_id} {wave_filename}")
                    midi_note_cache[note_key] = (wav_id, wave_filename)
                    
                    global_note_counter += 1
                    local_idx += 1

                # 전체 타임라인에 배치
                all_notes.append((note.start, wav_id))

    # --- BMS 타임라인 구성 로직 ---
    all_notes.sort()
    measure_data = {}
    
    seconds_per_measure = (60.0 / bpm) * 4
    RESOLUTION = 192 

    for start_time, wav_id in all_notes:
        measure_num = int(start_time / seconds_per_measure)
        rel_pos_raw = (start_time % seconds_per_measure) / seconds_per_measure
        rel_pos = int(round(rel_pos_raw * (RESOLUTION - 1)))

        if measure_num not in measure_data:
            measure_data[measure_num] = {}
        if rel_pos not in measure_data[measure_num]:
            measure_data[measure_num][rel_pos] = []
        measure_data[measure_num][rel_pos].append(wav_id)

    bms_content = [
        f"#TITLE Combined_Project", 
        f"#ARTIST Multi_MIDI_Export",
        f"#PLAYER 1", 
        f"#BPM {bpm:.2f}", 
        f"#LNTYPE 1", 
        ""
    ]
    bms_content.extend(wav_definitions)
    bms_content.append("")

    for m in sorted(measure_data.keys()):
        max_layers = max(len(ids) for ids in measure_data[m].values())
        for layer in range(max_layers):
            data_seq = ["00"] * RESOLUTION
            for pos, wav_ids in measure_data[m].items():
                if layer < len(wav_ids):
                    data_seq[pos] = wav_ids[layer]
            bms_content.append(f"#{m:03d}01:{''.join(data_seq)}")

    bms_file_path = os.path.join(OUTPUT_DIR, "combined.bms")
    try:
        with open(bms_file_path, "w", encoding="cp949", errors="replace") as f:
            f.write("\n".join(bms_content))
    except Exception:
        with open(bms_file_path, "w", encoding="utf-8", errors="replace") as f:
            f.write("\n".join(bms_content))

    print(f"\n작업이 성공적으로 완료되었습니다!")
    print(f"잔향 처리 시간: {RELEASE_TIME_MS}ms")
    print(f"새로 추출된 고유 키음: {len(midi_note_cache)}개")
    print(f"저장 위치: {OUTPUT_DIR}")

if __name__ == "__main__":
    process_combined_bms()