// CafeMessages.cs — شكل الرسائل حسب unity_contract.md (v2)
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

[Serializable] public class MenuLine { public string item_code; public int qty = 1; }

[Serializable] public class Persona
{
    public string id; public string name_en; public string name_ar;
    public int guests = 1;
    public string[] needs; public string[] allergies;
    public string order_text;
    public MenuLine[] items;
}

[Serializable] public class DayInfo
{
    public string open = "07:00"; public string close = "23:00"; public float sim_minutes_per_second = 4f, sim_min_per_s; public string clock;
    public string date, weekday_ar; public int weekday = -1;   // تاريخ اليوم الافتراضي ويوم الأسبوع (من الخادم)
    public float[] arrivals;                                    // عدد المجموعات المتوقع بكل ساعة (index = الساعة)
}

[Serializable] public class ServerMsg
{
    public string type, id, scenario, table, action, order_id, command_id, day_command_id;
    public string clock, status, po_id, error, title_ar, ts;
    public string staff_id, violation;
    public string color, task_id; public bool blink;   // led_set + مهام وكيل الوردية
    public string area;                                // mop_floor: hall / counter / kitchen / entrance
    public string duty, item_code; public float stay_min; public bool remake;
    public string to_table; public float seconds; public int qty;
    public float rate; public bool urgent; public string mode; public string watch_id, text, station, spill_id, assist_id, spot, liquid;          // relocate_guest {table, to_table, staff_id} / talk_to_guest {table, staff_id, seconds}   // take_order / remake_order / stop_duty (journey_contract.md)
    public string camera, alias; public int index;   // switch_camera من الداشبورد
    public string group_id, pager, res_id; public float minutes;   // انتظار الطاولة + الحجوزات + البريكات
    public float speed, sim_min_per_s; public int days;   // fast_forward {status: start|done, days}
    public bool unity_connected, ok, day_running;
    public Persona persona;
    public DayInfo day;
    public MenuLine[] items;
    public string[] scenarios, tables;
}

// رحلة "جرّب بنفسك": persona هون نص (مش كائن) فبتنقرأ لحالها من raw
[Serializable] public class JourneyMsg
{ [NonSerialized] public string raw;
    public string type, action, journey_id, persona, table, mode, forget, command_id;
    public int guests;
}

// لمبة الطاولة (lamp_contract.md): table_lamp = وحدة، table_lamps = كلهم
// world_state: صورة الكافيه كاملة من الخادم (كل 2 ث + عند أي تغيير)
[Serializable] public class WorldDay { public string status, clock, date, weekday_ar, mode; public float speed, sim_min_per_s; }
[Serializable] public class WorldTable { public string table, state, lamp, lamp_hex, source; public int guests, seats; }
[Serializable] public class WorldMsg { public string type; public bool open = true; public WorldDay day; public WorldTable[] tables; }

[Serializable] public class LampLine { public string table, state, hex, pattern, by; public int[] rgb; public int guests = -1; }
[Serializable] public class LampMsg { public string type, table, state, hex, pattern, by; public int[] rgb; public LampLine[] lamps; }

// الأرقام فوق راس كل موظف
[Serializable] public class StaffStat { public string id, label; public float head; }
[Serializable] public class StaffStatsMsg { public string type, clock; public StaffStat[] staff; }

/// Tiny JSON writer for outgoing messages (JsonUtility can't do free-form payloads).
public class J
{
    readonly StringBuilder sb = new StringBuilder("{");
    bool first = true;
    public static string Esc(string s)
    {
        if (s == null) return "null";
        var b = new StringBuilder("\"");
        foreach (var c in s)
        {
            switch (c)
            {
                case '"': b.Append("\\\""); break;
                case '\\': b.Append("\\\\"); break;
                case '\n': b.Append("\\n"); break;
                case '\r': break;
                case '\t': b.Append("\\t"); break;
                default: b.Append(c); break;
            }
        }
        return b.Append('"').ToString();
    }
    J Key(string k) { if (!first) sb.Append(','); first = false; sb.Append(Esc(k)).Append(':'); return this; }
    public J S(string k, string v) { Key(k).sb.Append(Esc(v)); return this; }
    public J N(string k, float v) { Key(k).sb.Append(v.ToString(CultureInfo.InvariantCulture)); return this; }
    public J B(string k, bool v) { Key(k).sb.Append(v ? "true" : "false"); return this; }
    public J Raw(string k, string json) { Key(k).sb.Append(string.IsNullOrEmpty(json) ? "null" : json); return this; }
    public J Arr(string k, IEnumerable<string> v)
    {
        Key(k).sb.Append('[');
        bool f = true;
        if (v != null) foreach (var s in v) { if (!f) sb.Append(','); f = false; sb.Append(Esc(s)); }
        sb.Append(']'); return this;
    }
    public J Items(string k, IEnumerable<MenuLine> v)
    {
        Key(k).sb.Append('[');
        bool f = true;
        if (v != null) foreach (var m in v)
        {
            if (!f) sb.Append(','); f = false;
            sb.Append("{\"item_code\":").Append(Esc(m.item_code)).Append(",\"qty\":").Append(m.qty).Append('}');
        }
        sb.Append(']'); return this;
    }
    public override string ToString() => sb.ToString() + "}";
}
