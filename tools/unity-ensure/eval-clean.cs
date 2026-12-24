// Read-only twin of eval-close.cs for unity-ensure.ps1 (script eval body): same checks, never quits.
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
    return "play=" + play + ";busy=" + busy + ";dirtyScene=" + dirtyScene + ";dirtyPrefab=" + dirtyPrefab;
}
return "clean";
