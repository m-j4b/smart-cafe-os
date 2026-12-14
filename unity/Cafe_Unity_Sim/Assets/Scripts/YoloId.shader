// YoloId.shader — بيرسم كل شخصية بلون رقمها (ID pass) عشان مربعات YOLO تطلع دقيقة 100% مع الحجب.
// ما تحطه على أي مادة: YoloDatasetCapture بيستعمله لحاله (Camera.RenderWithShader).
Shader "Hidden/YoloId"
{
    SubShader
    {
        Tags { "RenderType" = "Opaque" }
        Pass
        {
            ZWrite On
            ZTest LEqual
            Cull Back
            CGPROGRAM
            #pragma vertex vert
            #pragma fragment frag
            #include "UnityCG.cginc"
            float4 _IdColor;   // R = رقم الشخصية، G = الجزء (0 جسم، 1 هيرنيت، 2 قفاز)، B = 1 لأي شخصية
            struct v2f { float4 pos : SV_POSITION; };
            v2f vert(float4 v : POSITION) { v2f o; o.pos = UnityObjectToClipPos(v); return o; }
            float4 frag(v2f i) : SV_Target { return _IdColor; }
            ENDCG
        }
    }
}
