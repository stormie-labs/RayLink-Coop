// The same production commit runs directly for a host and after the ordered proof for a separate world.
#include "test_util.h"
#include "coop_give_plan.h"
#include "srv/coop_levels_journal.h"

namespace
{
using namespace coop;
using namespace give_plan;
struct Inventory
{
	unsigned left = 30, given = 0, calls = 0;
	bool fail = false, moved = false;
	bool matches(const Box& box) const { return box.id == 1 ? box.count == left : box.id == 2 && !moved; }
	bool move(const Box&, bool back) { moved = !back; return true; }
	uint16_t create(uint16_t count)
	{
		++calls;
		if (fail)
			return kNoId;
		given += count;
		return 41;
	}
	void debit(const Box&, uint16_t count, uint16_t) { left -= count; }
};

void give_loss(bool separate)
{
	for (unsigned stop = 0; stop < 6; ++stop)
	for (bool fail : {false, true})
	{
		Inventory inv;
		inv.fail = fail;
		Plan p;
		p.sender = 11;
		p.receiver = 12;
		p.amount = 20;
		p.section = "cell";
		p.boxes.push_back({1, 30, 0, 100});
		const std::string intent = p.encode();
		REQUIRE(!intent.empty());
		world_ops::Book b;
		auto n = b.issue("key", 1);
		auto restart = [&]() {
			Writer w;
			b.write(w);
			Reader r(w.ptr(), w.size());
			world_ops::Book next;
			REQUIRE(next.read(r));
			b = std::move(next);
		};
		if (stop == 0) restart();
		CHECK(inv.left == 30 && inv.given == 0);
		REQUIRE(b.admit("key", n, intent));
		if (stop == 1) restart();
		auto deliver = [&]() {
			Plan decoded;
			if (separate)
			{
				levels::journal::Entry row;
				REQUIRE(levels::journal::body_entry(levels::wire::LevelEntityHead::Operation, world_ops::Proof{3,n,0,intent}, row));
				Reader r(row.body.data(), row.body.size());
				world_ops::Proof proof;
				REQUIRE(proof.read(r));
				REQUIRE(decoded.decode(proof.intent));
			}
			else REQUIRE(decoded.decode(intent));
			b.decide("key", n, intent, [&](world_ops::Answer& a) { commit(decoded, inv, a); });
		};
		deliver();
		if (stop == 2) restart();
		deliver();
		if (stop == 3) restart();
		CHECK(!b.receive("another", n));
		if (stop == 4) restart();
		deliver();
		CHECK(b.receive("key", n));
		if (stop == 5) restart();
		deliver();
		CHECK_EQ(inv.calls, 1u);
		CHECK_EQ(inv.left, fail ? 30u : 10u);
		CHECK_EQ(inv.given, fail ? 0u : 20u);
	}
}
} // namespace

TEST(give_plan_coop_loss) { give_loss(false); }
TEST(give_plan_server_loss) { give_loss(true); }

TEST(give_plan_mixed_rollback_and_concurrent_use)
{
	Inventory inv;
	Plan p;
	p.amount = 20;
	p.boxes = {{1,30,0,100},{2,10,0,101}};
	inv.fail = true;
	world_ops::Answer answer;
	commit(p, inv, answer);
	CHECK(answer.reason && !inv.moved && inv.left == 30 && inv.given == 0);
	CHECK_EQ(remaining(30, 10, 26), 6);
	CHECK_EQ(remaining(30, 10, 30), 10);
}
