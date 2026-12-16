// Run the save path on a proxy with the opposite model rotation and an independent camera pitch.
using u32 = unsigned;
namespace GameGraph { using _GRAPH_ID = unsigned; }
struct CSE_ALifeCreatureAbstract
{
	unsigned m_tNodeID = 0, m_tGraphID = 0;
	float o_Position = 0, o_model = 0;
	struct { float yaw = 0, pitch = 0, roll = 0; } o_torso;
} saved;
using CSE_ALifeDynamicObject = CSE_ALifeCreatureAbstract;
template <class T> T smart_cast(CSE_ALifeDynamicObject* e) { return e; }
struct World
{
	bool get_alife() { return true; }
	World& alife() { return *this; }
	World& objects() { return *this; }
	CSE_ALifeDynamicObject* object(unsigned, bool) { return &saved; }
	bool get_level_graph() { return false; }
	bool get_game_graph() { return false; }
	World& level_graph() { return *this; }
	World& game_graph() { return *this; }
	bool valid_vertex_id(unsigned) { return false; }
};
World& ai() { static World w; return w; }
struct CGameObject
{
	unsigned ID() const { return 42; }
	float Position() const { return 5; }
	CGameObject& ai_location() { return *this; }
	unsigned level_vertex_id() const { return 0; }
	unsigned game_vertex_id() const { return 0; }
	float XFORM() const { return -1.6f; }
};
float body_yaw(float rotation) { return rotation; }
namespace vehicles { void save_position(unsigned, float&) {} }
namespace players
{
bool driven = false;
bool avatar_view(unsigned id, float& yaw, float& pitch)
{
	if (!driven || id != 42) return false;
	yaw = 1.4f;
	pitch = -0.2f;
	return true;
}
}

@SYNC@

int main()
{
	CGameObject obj;
	saved.o_torso.yaw = 0.7f;
	saved.o_torso.pitch = 0.1f;
	sync_server_entity(&obj);
	if (saved.o_torso.yaw != 0.7f || saved.o_torso.pitch != 0.1f) return 3;
	players::driven = true;
	sync_server_entity(&obj);
	if (saved.o_model != -1.6f) return 4;
	if (saved.o_torso.yaw != 1.4f || saved.o_torso.pitch != -0.2f) return 1;
	return saved.o_Position == 5 ? 0 : 2;
}
