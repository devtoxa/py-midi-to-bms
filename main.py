import os
from pydub import AudioSegment
import pretty_midi

# 1. 경로 설정 (원본 파일 위치)
WAV_DIR = "source/wav"
MIDI_DIR = "source/midi"
OUTPUT_DIR = os.path.join("output", "combined")

def int_to_36(n):
    """BMS용 36진수 변환 (01~ZZ, 최대 1295개)"""
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    if n > 1295:
        return "ZZ"
    # 00은 무음을 의미하므로 1부터 시작하는 n을 36진수 두 자리로 변환
    return chars[(n // 36) % 36] + chars[n % 36]

def process_combined_bms():
    # 출력 폴더 생성
    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)

    # MIDI 파일 목록 가져오기
    midi_files = [f for f in os.listdir(MIDI_DIR) if f.lower().endswith(('.mid', '.midi'))]
    if not midi_files:
        print("MIDI 파일이 없습니다. source/midi 폴더를 확인하세요.")
        return

    all_notes = []         # (시작시간, wav_id) 저장용
    wav_definitions = []   # #WAVXX 정의문 저장용
    global_note_counter = 1 # 36진수 ID 생성을 위한 카운터

    # 기준 BPM 설정 (첫 번째 파일의 첫 번째 템포 변경값 사용)
    try:
        first_midi_path = os.path.join(MIDI_DIR, midi_files[0])
        first_midi = pretty_midi.PrettyMIDI(first_midi_path)
        # get_tempo_changes() returns (times, bpms)
        bpm = first_midi.get_tempo_changes()[1][0]
    except Exception:
        bpm = 120.0

    print(f"작업 시작... (기준 BPM: {bpm:.2f})")

    # 2. 모든 MIDI/WAV 쌍 순회하며 키음 추출
    for m_file in midi_files:
        base_name = os.path.splitext(m_file)[0]
        w_file = base_name + ".wav"

        wav_path = os.path.join(WAV_DIR, w_file)
        midi_path = os.path.join(MIDI_DIR, m_file)

        if not os.path.exists(wav_path):
            print(f"경고: {w_file} 파일이 없습니다. {m_file} 처리를 건너뜁니다.")
            continue

        # 오디오 및 미디 로드
        audio = AudioSegment.from_wav(wav_path)
        midi_data = pretty_midi.PrettyMIDI(midi_path)
        
        local_idx = 1 # 파일 내 순번

        for instrument in midi_data.instruments:
            # 시간 순서대로 정렬
            notes = sorted(instrument.notes, key=lambda x: x.start)
            
            for note in notes:
                if global_note_counter > 1295:
                    print("최대 키음 개수(1295개)를 초과했습니다.")
                    break

                # 정밀한 밀리초 단위 계산
                start_ms = int(note.start * 1000)
                end_ms = int(note.end * 1000)
                
                # 키음 자르기 (음이 너무 짧으면 최소 50ms 확보)
                if end_ms - start_ms < 50:
                    end_ms = start_ms + 50
                
                # 추출 및 페이드 아웃 처리 (뚝 끊기는 소리 방지)
                # 원본 오디오 길이를 초과하지 않도록 처리됨
                extract = audio[start_ms:end_ms]
                if len(extract) > 50:
                    extract = extract.fade_out(50)

                # 파일 저장 (파일명 형식: pn1-001.wav)
                wave_filename = f"{base_name}-{local_idx:03d}.wav"
                save_path = os.path.join(OUTPUT_DIR, wave_filename)
                extract.export(save_path, format="wav")

                # BMS 정의 및 타임라인 데이터 추가
                wav_id = int_to_36(global_note_counter)
                wav_definitions.append(f"#WAV{wav_id} {wave_filename}")
                all_notes.append((note.start, wav_id))

                local_idx += 1
                global_note_counter += 1

    # 3. 마디 데이터 배치 (BMS 타임라인 생성)
    all_notes.sort() # 전체 음원 시간순 정렬
    measure_data = {} # { 마디번호: { 상대위치: [wav_ids] } }
    
    # 4/4박자 기준 1마디당 시간(초)
    seconds_per_measure = (60.0 / bpm) * 4
    # BMS 표준 해상도 (보통 192 또는 96 사용)
    RESOLUTION = 192 

    for start_time, wav_id in all_notes:
        measure_num = int(start_time / seconds_per_measure)
        # 마디 내 상대적 위치 (0 ~ 191)
        rel_pos_raw = (start_time % seconds_per_measure) / seconds_per_measure
        rel_pos = int(round(rel_pos_raw * (RESOLUTION - 1)))

        if measure_num not in measure_data:
            measure_data[measure_num] = {}
        
        # 같은 위치에 여러 음이 올 경우 리스트로 저장
        if rel_pos not in measure_data[measure_num]:
            measure_data[measure_num][rel_pos] = []
        measure_data[measure_num][rel_pos].append(wav_id)

    # 4. BMS 파일 내용 조립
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

    # 마디 데이터 작성
    for m in sorted(measure_data.keys()):
        # 같은 위치에 여러 음이 있는 경우를 대비해 여러 채널(01번 배경음 레이어) 활용
        # 여기서는 최대 겹침 횟수만큼 채널 줄을 생성
        max_layers = max(len(ids) for ids in measure_data[m].values())
        
        for layer in range(max_layers):
            data_seq = ["00"] * RESOLUTION
            for pos, wav_ids in measure_data[m].items():
                if layer < len(wav_ids):
                    data_seq[pos] = wav_ids[layer]
            
            # #00101:XXXXXXXX... 형식 (채널 01은 배경음 재생)
            bms_content.append(f"#{m:03d}01:{''.join(data_seq)}")

    # 5. 파일 최종 저장
    bms_file_path = os.path.join(OUTPUT_DIR, "combined.bms")
    # CP949 인코딩으로 저장하여 구형 BMS 플레이어 호환성 유지
    try:
        with open(bms_file_path, "w", encoding="cp949") as f:
            f.write("\n".join(bms_content))
    except UnicodeEncodeError:
        # 파일명 등에 특수문자가 있을 경우 UTF-8로 대체 저장
        with open(bms_file_path, "w", encoding="utf-8") as f:
            f.write("\n".join(bms_content))

    print(f"\n성공적으로 완료되었습니다!")
    print(f"위치: {OUTPUT_DIR}")
    print(f"추출된 키음: {global_note_counter - 1}개")
    print(f"총 마디 수: {max(measure_data.keys()) + 1 if measure_data else 0}")

if __name__ == "__main__":
    # 라이브러리 체크
    try:
        process_combined_bms()
    except ImportError as e:
        print(f"필요한 라이브러리가 없습니다: {e}")
        print("명령어: pip install pydub pretty_midi")