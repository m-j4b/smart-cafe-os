// CafeMarker.cs — نقطة في المشهد (باب، كاونتر، طاولة...). اسحبها بالماوس لمكانها الصحيح.
using UnityEngine;

public class CafeMarker : MonoBehaviour
{
    public Color color = Color.cyan;
    public float radius = 0.25f;

    void OnDrawGizmosSelected()   // بس لما تختارها بالمحرر
    {
        Gizmos.color = color;
        Gizmos.DrawSphere(transform.position + Vector3.up * 0.05f, radius);
        Gizmos.DrawLine(transform.position, transform.position + Vector3.up * 2f);
#if UNITY_EDITOR
        UnityEditor.Handles.Label(transform.position + Vector3.up * 2.1f, name);
#endif
    }
}
