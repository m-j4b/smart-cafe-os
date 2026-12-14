// JourneyPovCam.cs — كاميرا عين زبون "جرّب بنفسك" (alias journey_pov): على مستوى عيونه، ثابتة (بدون هزّة العظام)،
// بتطلع لقدّام وهو ماشي وعالطاولة وهو قاعد. جسمه ما بيبين بالكاميرا (layer 30) عشان ما نشوف جوّا راسه.
using UnityEngine;

public class JourneyPovCam : MonoBehaviour
{
    public const int HiddenLayer = 30;
    public Transform target;     // الزبون
    float eye = 1.6f;            // ارتفاع العين فوق رجليه (واقف)
    float pitch = 6f, yaw;
    Camera cam;

    public void Follow(Transform who)
    {
        if (target && target != who) SetLayer(target, 0);
        target = who;
        if (!cam) cam = GetComponent<Camera>();
        if (!who) return;
        // ارتفاع العين من أعلى الموديل (أدق من عظمة الراس اللي بتتهز مع المشي)
        float top = 0;
        foreach (var r in who.GetComponentsInChildren<Renderer>()) top = Mathf.Max(top, r.bounds.max.y - who.position.y);
        if (top > 0.5f) eye = Mathf.Clamp(top - 0.12f, 0.9f, 1.85f);
        SetLayer(who, HiddenLayer);
        if (cam) { cam.cullingMask &= ~(1 << HiddenLayer); cam.nearClipPlane = 0.08f; cam.fieldOfView = 68f; }
        yaw = who.eulerAngles.y;
        transform.position = EyePos(false);
        transform.rotation = Quaternion.Euler(pitch, yaw, 0);
    }

    static void SetLayer(Transform t, int layer)
    {
        foreach (var r in t.GetComponentsInChildren<Renderer>(true)) r.gameObject.layer = layer;
    }

    Vector3 EyePos(bool seated)
    {
        var fwd = Vector3.ProjectOnPlane(target.forward, Vector3.up).normalized;
        float h = seated ? eye * 0.72f : eye;                             // قاعد: العين أوطى
        var p = target.position; p.y = Walker.FloorY;
        return p + Vector3.up * h + fwd * 0.1f;
    }

    void LateUpdate()
    {
        if (!target) return;
        var cust = target.GetComponent<CustomerAgent>();
        bool seated = cust && cust.walker && cust.walker.Seated;
        bool wheel = cust && cust.wheelchair;
        float wantPitch = seated ? 24f : 6f;
        float wantYaw = target.eulerAngles.y;
        if (seated && cust.table)                                         // قاعد: بيطلع عالطاولة
        {
            var d = (cust.table.transform.position - target.position).With(y: 0);
            if (d.sqrMagnitude > 0.01f) wantYaw = Quaternion.LookRotation(d).eulerAngles.y;
        }
        pitch = Mathf.Lerp(pitch, wantPitch, Time.deltaTime * 2.5f);
        yaw = Mathf.LerpAngle(yaw, wantYaw, Time.deltaTime * 4f);
        transform.position = Vector3.Lerp(transform.position, EyePos(seated || wheel), Time.deltaTime * 6f);
        transform.rotation = Quaternion.Euler(pitch, yaw, 0);
    }

    void OnDisable() { }
}
