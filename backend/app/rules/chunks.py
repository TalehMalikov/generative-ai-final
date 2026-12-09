# chunks.py
#
# Splits a conversation's transcript into overlapping chunks for the vector store,
# and picks which of a day's conversations to index.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] LangChain text splitters (RecursiveCharacterTextSplitter): https://pypi.org/project/langchain-text-splitters/

from langchain_text_splitters import RecursiveCharacterTextSplitter

CHUNK_CHARS = 600       # about a minute of talk; a transcript averages 700 characters
OVERLAP_CHARS = 120     # a sentence cut at the edge of a chunk is whole in the next one

# [0] paragraph, then sentence, then word breaks, in that order; a sentence keeps its full stop
splitter = RecursiveCharacterTextSplitter(chunk_size=CHUNK_CHARS, chunk_overlap=OVERLAP_CHARS, keep_separator="end",
                                          separators=["\n\n", "\n", ". ", "? ", "! ", " ", ""])


def split_transcript(transcript):
    """
    Helper method for splitting one transcript into chunks.

    :param transcript: The conversation's text
    :return: List of chunk texts, empty if there is no text
    """
    if not transcript or not transcript.strip():
        return []
    return splitter.split_text(transcript.strip())


def latest_conversations(conversations):
    """
    Helper method for picking the conversations to index from a device-day's transcribed ones.
    When late frames extend a conversation, it gets a new end and a second transcript;
    the one with the latest end replaces the shorter one.

    :param conversations: List of dicts with start_ms, end_ms and transcript
    :return: Dict of (start_ms, end_ms) to transcript, one per start
    """
    latest = {}
    for c in sorted(conversations, key=lambda c: (c["start_ms"], c["end_ms"])):
        latest[c["start_ms"]] = c
    return {(c["start_ms"], c["end_ms"]): c["transcript"] for c in latest.values() if c["transcript"]}

### EOF
