// Graceful close for unity-ensure.ps1 (script eval body).
// Check and quit happen in one editor-thread call, so nothing can become dirty in between.
// Quits only when the editor is clean; otherwise returns "refused;..." and does nothing.
bool dirtyScene = false;
for (int i = 0; i < UnityEngine.SceneManagement.SceneManager.sceneCount; i++)
{
    if (UnityEngine.SceneManagement.SceneManager.GetSceneAt(i).isDirty) { dirtyScene = true; }
}
var stage = UnityEditor.SceneManagement.PrefabStageUtility.GetCurrentPrefabStage();
bool dirtyPrefab = stage != null && stage.scene.isDirty;
bool play = UnityEditor.EditorApplication.isPlayingOrWillChangePlaymode;
bool busy = UnityEditor.EditorApplication.isCompiling || UnityEditor.EditorApplication.isUpdating;
if (dirtyScene || dirtyPrefab || play || busy)
{
    return "refused;play=" + play + ";busy=" + busy + ";dirtyScene=" + dirtyScene + ";dirtyPrefab=" + dirtyPrefab;
}
// Direct call: delayCall never fires while the editor is unfocused and not ticking.
UnityEditor.EditorApplication.Exit(0);
return "closing";
