// AtlasFix.cs — الطاولات والكراسي والحيطان بيونيتي كانت رمادية/بيضا لأن صورة الـAtlas ما انصدّرت جوّا الـFBX
// (الـFBX بيأشر على مجلد .fbm مش موجود). هون بنحط نفس الصورة من بليندر (Resources/Atlas_baseColor.png)
// على مادة Atlas، فبتصير الطاولات سودا متل بليندر بالزبط (اللي اتدرّب عليها يولو).
using UnityEngine;
#if UNITY_EDITOR
using UnityEditor;
#endif

public static class AtlasFix
{
    static Texture2D tex;

    public static int Apply()
    {
        if (!tex) tex = Resources.Load<Texture2D>("Atlas_baseColor");
        if (!tex) { Debug.LogWarning("[AtlasFix] Resources/Atlas_baseColor.png not found"); return 0; }
        int n = 0;
        var done = new System.Collections.Generic.HashSet<Material>();
        foreach (var r in Object.FindObjectsByType<Renderer>(FindObjectsInactive.Include, FindObjectsSortMode.None))
            foreach (var m in r.sharedMaterials)
            {
                if (!m || done.Contains(m) || !m.name.StartsWith("Atlas")) continue;
                done.Add(m);
                if (m.mainTexture != tex)
                {
                    m.mainTexture = tex;
                    m.color = Color.white;                                       // بليندر: Base Color = الصورة نفسها
                    if (m.HasProperty("_Glossiness")) m.SetFloat("_Glossiness", 0.25f);
                    if (m.HasProperty("_Metallic")) m.SetFloat("_Metallic", 0f);
                    n++;
                }
            }
        if (n > 0) Debug.Log($"[AtlasFix] Atlas texture applied to {n} material(s)");
        return n;
    }

    [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
    static void OnPlay() => Apply();

#if UNITY_EDITOR
    [InitializeOnLoadMethod]
    static void InEditor()
    {
        EditorApplication.delayCall += () => Apply();
        UnityEditor.SceneManagement.EditorSceneManager.sceneOpened += (s, m) => Apply();    }
#endif
}
