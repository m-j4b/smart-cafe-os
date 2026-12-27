// CustomerAgent.cs — زبون: يدخل، يقعد، يطلب، ياكل، يطلب الحساب، يطلع.
using System.Collections;
using UnityEngine;

public class CustomerAgent : MonoBehaviour
{
    public CafeTable table;
    public int seat = -1;
    public bool wheelchair;
    public string personaId = "regular";
    public string category = "regular";   // regular / child / elderly / wheelchair / blind (من اسم الموديل، لداتا YOLO)
    public bool served;
    public bool leaving;
    public Vector3[] exitPath;            // من الباب لسيارته بالباركينق (إذا جاي بسيارة)

    [HideInInspector] public Walker walker;
    [HideInInspector] public ProceduralWalk anim;
    float sitDrop;

    void Awake()
    {
        walker = GetComponent<Walker>();
        anim = GetComponentInChildren<ProceduralWalk>();
    }

    public IEnumerator WalkTo(Vector3 target)
    {
        Stand();
        yield return walker.Follow(CafeSim.I.Route(transform.position, target));
    }

    public void SitAt(CafeTable t, int s)
    {
        if (leaving || !t) return;        // قام يطلع وهو لسا ماشي للكرسي: ما يقعد بنص الطريق
        table = t; seat = s;
        if (!t.guests.Contains(this)) t.guests.Add(this);
        var seatPos = t.SeatPos(s); seatPos.y = Walker.FloorY;
        transform.position = seatPos;
        walker.FaceNow(seatPos + t.FacingFrom(s));    // وجهه للطاولة (بالطاولة الطويلة: لقدّام، مش لنصها)
        walker.Seated = true;
        if (!wheelchair && anim)
        {
            anim.sitting = true;
            // الفخذ أفقي فوق المقعد: مفصل الورك فوق سطح الكرسي بسماكة الفخذ، والجسم لورا شوي (ظهره عند ظهر الكرسي)
            sitDrop = Mathf.Max(0f, anim.HipHeight - (CafeSim.I.chairSeatHeight + CafeSim.I.sitHipLift));
            transform.position += -transform.forward * CafeSim.I.sitBack - Vector3.up * sitDrop;
        }
    }

    public void Stand()
    {
        if (walker) walker.Seated = false;
        if (anim && anim.sitting)
        {
            anim.sitting = false;
            var p = transform.position; p.y = Walker.FloorY; transform.position = p;
            sitDrop = 0;
        }
    }

    public IEnumerator GoSit(CafeTable t)
    {
        int s = t.FreeSeat(wheelchair);
        if (s < 0) s = 0;
        seat = s;
        if (!t.guests.Contains(this)) t.guests.Add(this);
        yield return WalkTo(t.ApproachPos(s));
        if (leaving || !this) yield break;                 // انطلب منه يطلع وهو ماشي: Leave() هو اللي بيمشّيه
        yield return walker.Follow(new[] { t.SeatPos(s) });
        if (leaving || !this) yield break;
        SitAt(t, s);
    }

    public IEnumerator RaiseHand(float seconds)
    {
        if (anim) anim.raiseHand = true;
        yield return new WaitForSeconds(seconds);
        if (anim) anim.raiseHand = false;
    }

    // احتياط: ما في حدا بيمشي وهو بوضعية القعدة
    void LateUpdate()
    {
        if (anim && anim.sitting && walker && walker.Moving) Stand();
    }

    void OnDestroy()
    {
        if (table) table.guests.Remove(this);           // ما يضل زبون "ميت" بقائمة الطاولة (كانت تضل محجوزة)
    }

    public IEnumerator Leave()
    {
        if (leaving) yield break;                        // أمرين طلوع لنفس الزبون: واحد بيكفي
        leaving = true;
        if (table) { table.guests.Remove(this); }
        Stand();
        if (table) yield return walker.Follow(new[] { table.ApproachPos(Mathf.Max(0, seat)) });
        yield return walker.Follow(CafeSim.I.Route(transform.position, CafeSim.I.Door));
        if (exitPath != null && exitPath.Length > 0) yield return walker.Follow(exitPath);   // جاي بسيارة: يرجع عليها
        Destroy(gameObject);
    }
}
