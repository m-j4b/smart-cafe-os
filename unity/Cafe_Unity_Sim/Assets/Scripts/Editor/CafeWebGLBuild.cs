// CafeWebGLBuild.cs — نسخة متصفح (WebGL) من المحاكاة: الحكام بيفتحوها برابط بدون ما جهازك يكون شغّال.
// Cafe > 3) Build WebGL (browser)  ← بيطلع مجلد WebGL_Build جنب المشروع (index.html + Build/)
// كمان بيشتغل لحاله إذا انعمل ملف Temp/build_webgl.trigger (عشان Claude يقدر يبنيه بدون ما يكبس بالقائمة)
using System.IO;
using UnityEditor;
using UnityEditor.Build.Reporting;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;

[InitializeOnLoad]
public static class CafeWebGLBuild
{
    const string Trigger = "Temp/build_webgl.trigger";
    const string Result = "Temp/build_webgl.result";
    public static string OutDir => Path.GetFullPath(Path.Combine(Application.dataPath, "../../WebGL_Build"));
    static double nextCheck;

    static CafeWebGLBuild()
    {
        EditorApplication.update += () =>
        {
            if (EditorApplication.timeSinceStartup < nextCheck) return;
            nextCheck = EditorApplication.timeSinceStartup + 2;
            if (!File.Exists(Trigger) || EditorApplication.isPlayingOrWillChangePlaymode || EditorApplication.isCompiling) return;
            File.Delete(Trigger);
            EditorApplication.delayCall += Build;
        };
    }

    [MenuItem("Cafe/3) Build WebGL (browser)")]
    public static void Build()
    {
        if (EditorApplication.isPlaying) { Write("ERROR: stop Play mode first"); return; }
        Write("RUNNING " + System.DateTime.Now);
        try
        {
            if (Application.isBatchMode && File.Exists("Assets/Scenes/CafeSim.unity")) EditorSceneManager.OpenScene("Assets/Scenes/CafeSim.unity");
            // نفس المشهد الحالي بعد آخر تحديث من بليندر
            CafeSceneBuilder.Build();
            var scene = EditorSceneManager.GetActiveScene();
            EditorSceneManager.SaveScene(scene);

            AlwaysInclude("Standard");
            AlwaysInclude("Sprites/Default");

            PlayerSettings.WebGL.compressionFormat = WebGLCompressionFormat.Gzip;
            PlayerSettings.WebGL.decompressionFallback = true;      // بيشتغل على أي سيرفر (حتى بدون Content-Encoding)
            PlayerSettings.WebGL.dataCaching = true;
            PlayerSettings.WebGL.initialMemorySize = 512;
            PlayerSettings.WebGL.maximumMemorySize = 2048;
            PlayerSettings.WebGL.exceptionSupport = WebGLExceptionSupport.ExplicitlyThrownExceptionsOnly;
            PlayerSettings.runInBackground = true;
            // wasm-emscripten-finalize كان يكرش (0xC0000409) بخطوة legalize-js-interface: Wasm 2023 (BigInt) بيلغي هالخطوة
            var w23 = typeof(PlayerSettings.WebGL).GetProperty("wasm2023"); if (w23 != null) w23.SetValue(null, true);
            PlayerSettings.WebGL.debugSymbolMode = WebGLDebugSymbolMode.Off;
            PlayerSettings.SetManagedStrippingLevel(UnityEditor.Build.NamedBuildTarget.WebGL, ManagedStrippingLevel.High);
            PlayerSettings.SetIl2CppCodeGeneration(UnityEditor.Build.NamedBuildTarget.WebGL, UnityEditor.Build.Il2CppCodeGeneration.OptimizeSize);
            PlayerSettings.stripEngineCode = true;
            PlayerSettings.productName = "Smart Cafe Sim";

            Directory.CreateDirectory(OutDir);
            var opts = new BuildPlayerOptions
            {
                scenes = new[] { scene.path },
                locationPathName = OutDir,
                target = BuildTarget.WebGL,
                targetGroup = BuildTargetGroup.WebGL,
                options = BuildOptions.None
            };
            var rep = BuildPipeline.BuildPlayer(opts);
            var s = rep.summary;
            Write($"{s.result} size={s.totalSize / (1024 * 1024)}MB time={s.totalTime} errors={s.totalErrors} out={OutDir}");
            if (Application.isBatchMode) EditorApplication.Exit(s.result == BuildResult.Succeeded ? 0 : 1);
        }
        catch (System.Exception e) { Write("ERROR: " + e); }
    }

    static void AlwaysInclude(string name)
    {
        var sh = Shader.Find(name); if (!sh) return;
        var gs = AssetDatabase.LoadAssetAtPath<GraphicsSettings>("ProjectSettings/GraphicsSettings.asset");
        if (!gs) return;
        var so = new SerializedObject(gs);
        var arr = so.FindProperty("m_AlwaysIncludedShaders");
        for (int i = 0; i < arr.arraySize; i++) if (arr.GetArrayElementAtIndex(i).objectReferenceValue == sh) return;
        arr.InsertArrayElementAtIndex(arr.arraySize);
        arr.GetArrayElementAtIndex(arr.arraySize - 1).objectReferenceValue = sh;
        so.ApplyModifiedProperties();
    }

    static void Write(string s) { Debug.Log("[CafeWebGL] " + s); File.WriteAllText(Result, s); }
}
