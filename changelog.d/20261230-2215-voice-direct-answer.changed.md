- Module `speak`: a spoken answer no longer waits in a review window. A clear one (yes, no, one option) is sent after a spoken
  acknowledgement that Esc or a click cancels; any other is read back and confirmed out loud. The microphone only opens after a
  question marked by the Producer, `<!-- say? <id>: … -->`, about one open decision: no longer after the announcements of the
  desk, nor after a mere question mark. Deletion, publication, sending to others (new registry field `irreversible`, or the words
  of the question): a click only, refused by the server. The Producer sees that the answer was spoken and the words heard.
  A click on a decision already answered elsewhere is refused. **Upgrading**: deploy `dispatch web modules`, restart
  `maestro-web`, reload the pages, **then** add "Spoken sentence" of `prompts/producer.md` (section 5) to the `producer.md` of the
  instance: until then the microphone no longer opens. See [modules/speak/reply.md](modules/speak/reply.md).
