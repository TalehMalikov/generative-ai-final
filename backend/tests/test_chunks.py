# test_chunks.py
#
# Tests for the indexer's pure logic: splitting transcripts and picking which
# conversations of a day to index.
##

from app.rules.chunks import CHUNK_CHARS, latest_conversations, split_transcript
from app.shared.embeddings import to_pgvector

T0 = 1_773_471_900_000


def talk(start, end, transcript="hello"):
    return {"start_ms": start, "end_ms": end, "transcript": transcript}


def test_a_short_transcript_is_one_chunk():
    assert split_transcript("  Morning. Cold one today.  ") == ["Morning. Cold one today."]


def test_no_text_gives_no_chunks():
    assert split_transcript(None) == [] and split_transcript("   ") == []


def test_a_long_transcript_is_split_with_overlap_and_nothing_lost():
    sentences = [f"Sentence number {i} is about the checkup." for i in range(60)]
    chunks = split_transcript(" ".join(sentences))
    assert len(chunks) > 1
    assert all(len(c) <= CHUNK_CHARS for c in chunks)
    # every sentence is in some chunk, and neighbours share text
    assert all(any(s.rstrip(".") in c for c in chunks) for s in sentences)
    assert chunks[0][-40:].split(". ")[-1] in chunks[1]
    # a chunk starts with a sentence, not with the last one's full stop
    assert all(c[0].isalnum() for c in chunks)


def test_the_longest_conversation_with_a_start_replaces_shorter_ones():
    picked = latest_conversations([talk(T0, T0 + 9000, "long"), talk(T0, T0 + 4000, "short"),
                                   talk(T0 + 60_000, T0 + 61_000, "other")])
    assert picked == {(T0, T0 + 9000): "long", (T0 + 60_000, T0 + 61_000): "other"}


def test_conversations_without_text_are_not_indexed():
    assert latest_conversations([talk(T0, T0 + 1000, None), talk(T0 + 5000, T0 + 6000, "")]) == {}


def test_vectors_are_written_the_way_pgvector_reads_them():
    assert to_pgvector([0.5, -1, 0.1234567]) == "[0.500000,-1.000000,0.123457]"

### EOF
