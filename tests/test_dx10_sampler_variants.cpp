// RayLink unit tests: the sampler records keep the state an anisotropy switch replaces (engine/src/Layers/xrRenderDX10/
// StateManager/dx10SamplerVariants.h). The scene pass turns the configured anisotropy on and off once a frame each; a
// switch creates a state only for a description that neither the state nor the spare has. The cache code of the renderer
// (xrRender/coop/sampler_reuse.h) runs switch_record, forget_variant and release_extras over its records; the fakes here
// stand for the device, its state objects and the DX12 geometry variants.
#include "test_util.h"

#include "../engine/src/Layers/xrRenderDX10/StateManager/dx10SamplerVariants.h"

#include <memory>
#include <vector>

namespace
{
constexpr int kLinear = 1;
constexpr int kAnisotropic = 2;

// Three 4-byte fields: no padding, so the bitwise comparison of the header sees only the fields.
struct FakeDesc
{
	int filter = kLinear;
	unsigned int anisotropy = 1;
	float bias = 0.0f;
};

struct FakeState
{
	FakeDesc desc;
	int refs = 1;
	void GetDesc(FakeDesc* out) const { *out = desc; }
	void Release() { --refs; }
};

struct Record
{
	FakeState* m_pState = nullptr;
	FakeState* m_spare = nullptr;
};

// The device: owns every state it made, counts the creates, fails the creates it is told to fail.
struct FakeDevice
{
	std::vector<std::unique_ptr<FakeState>> made;
	int creates = 0;
	bool fail = false;

	long operator()(const FakeDesc& desc, FakeState** out)
	{
		++creates;
		if (fail)
		{
			*out = nullptr;
			return static_cast<long>(0x8007000EUL); // E_OUTOFMEMORY
		}
		made.push_back(std::make_unique<FakeState>());
		made.back()->desc = desc;
		*out = made.back().get();
		return 0;
	}

	int live() const
	{
		int count = 0;
		for (const auto& state : made)
			count += state->refs > 0 ? 1 : 0;
		return count;
	}
};

// What the stock re-creation makes for the switch to anisotropy level: the current description with the level, which the
// validation drops back to 1 for a filter that is not anisotropic.
struct Anisotropy
{
	unsigned int level;
	void operator()(FakeDesc& desc) const { desc.anisotropy = desc.filter == kAnisotropic ? level : 1; }
};

FakeDesc stock_result(const FakeState& state, unsigned int level)
{
	FakeDesc desc = state.desc;
	Anisotropy{level}(desc);
	return desc;
}

bool same(const FakeDesc& a, const FakeDesc& b)
{
	return a.filter == b.filter && a.anisotropy == b.anisotropy && a.bias == b.bias;
}

Record first_state(FakeDevice& device, const FakeDesc& desc)
{
	Record record;
	device(desc, &record.m_pState);
	return record;
}

// A variant that follows its base state (the DX12 geometry sampler): an id, and Reset clears it.
struct FakeVariant
{
	int id = 0;
	int resets = 0;
	void Reset()
	{
		id = 0;
		++resets;
	}
};
} // namespace

TEST(dx10_sampler_variants_a_description_the_switch_does_not_change_keeps_its_state)
{
	FakeDevice device;
	FakeDesc linear;
	Record record = first_state(device, linear);
	FakeState* const original = record.m_pState;

	for (int frame = 0; frame < 10; ++frame)
	{
		for (unsigned int level : {16u, 1u})
		{
			const auto step = dx10_sampler_variants::retarget<FakeDesc>(record, Anisotropy{level}, device);
			CHECK(step.kind == dx10_sampler_variants::Kind::kept);
			CHECK(record.m_pState == original);
		}
	}
	CHECK_EQ(device.creates, 1); // only the first state: 20 switches create nothing
	CHECK(record.m_spare == nullptr);
	CHECK_EQ(original->refs, 1);
}

TEST(dx10_sampler_variants_an_anisotropic_state_is_made_once_per_level_and_then_swapped)
{
	FakeDevice device;
	FakeDesc base;
	base.filter = kAnisotropic;
	Record record = first_state(device, base);

	const auto first = dx10_sampler_variants::retarget<FakeDesc>(record, Anisotropy{16}, device);
	CHECK(first.kind == dx10_sampler_variants::Kind::created);
	CHECK_EQ(record.m_pState->desc.anisotropy, 16u);
	CHECK_EQ(record.m_spare->desc.anisotropy, 1u);

	for (int frame = 0; frame < 10; ++frame)
	{
		for (unsigned int level : {1u, 16u})
		{
			const FakeDesc want = stock_result(*record.m_pState, level);
			const auto step = dx10_sampler_variants::retarget<FakeDesc>(record, Anisotropy{level}, device);
			CHECK(step.kind == dx10_sampler_variants::Kind::swapped);
			CHECK(same(record.m_pState->desc, want)); // what a draw binds is what the re-creation would have made
		}
	}
	CHECK_EQ(device.creates, 2);
	CHECK_EQ(device.live(), 2);
}

TEST(dx10_sampler_variants_a_spare_with_another_description_is_released_and_the_state_created)
{
	FakeDevice device;
	FakeDesc base;
	base.filter = kAnisotropic;
	Record record = first_state(device, base);
	dx10_sampler_variants::retarget<FakeDesc>(record, Anisotropy{16}, device); // spare: level 1, bias 0
	FakeState* const stale = record.m_spare;

	// a mip bias change re-creates the current state the stock way: the spare keeps the old bias
	FakeDesc biased = record.m_pState->desc;
	biased.bias = -1.0f;
	record.m_pState->Release();
	device(biased, &record.m_pState);

	const FakeDesc want = stock_result(*record.m_pState, 1);
	const auto step = dx10_sampler_variants::retarget<FakeDesc>(record, Anisotropy{1}, device);
	CHECK(step.kind == dx10_sampler_variants::Kind::created);
	CHECK(same(record.m_pState->desc, want));
	CHECK_EQ(record.m_pState->desc.bias, -1.0f);
	CHECK_EQ(stale->refs, 0);
	CHECK_EQ(record.m_spare->desc.anisotropy, 16u);
	CHECK_EQ(record.m_spare->desc.bias, -1.0f);
	CHECK_EQ(device.live(), 2);
}

TEST(dx10_sampler_variants_a_failed_create_leaves_the_record_without_a_state)
{
	FakeDevice device;
	FakeDesc base;
	base.filter = kAnisotropic;
	Record record = first_state(device, base);
	dx10_sampler_variants::retarget<FakeDesc>(record, Anisotropy{16}, device);
	FakeState* const replaced = record.m_pState;
	FakeState* const spare = record.m_spare;

	device.fail = true;
	const auto step = dx10_sampler_variants::retarget<FakeDesc>(record, Anisotropy{8}, device);
	CHECK(step.kind == dx10_sampler_variants::Kind::failed);
	CHECK_EQ(step.code, static_cast<long>(0x8007000EUL));
	CHECK(record.m_pState == nullptr); // as the failed stock re-creation left it: the cache skips such a record
	CHECK(record.m_spare == nullptr);
	CHECK_EQ(replaced->refs, 0);
	CHECK_EQ(spare->refs, 0);
	CHECK_EQ(device.live(), 0);
}

TEST(dx10_sampler_variants_a_variant_travels_with_its_base_state)
{
	using dx10_sampler_variants::Kind;
	FakeVariant variant, spare;

	variant.id = 1;
	spare.id = 2;
	dx10_sampler_variants::follow(Kind::kept, variant, spare);
	CHECK_EQ(variant.id, 1);
	CHECK_EQ(spare.id, 2);

	dx10_sampler_variants::follow(Kind::swapped, variant, spare);
	CHECK_EQ(variant.id, 2);
	CHECK_EQ(spare.id, 1);

	// created: the replaced state became the spare and takes its variant; the new state has none yet
	dx10_sampler_variants::follow(Kind::created, variant, spare);
	CHECK_EQ(variant.id, 0);
	CHECK_EQ(spare.id, 2);

	variant.id = 5;
	dx10_sampler_variants::follow(Kind::failed, variant, spare);
	CHECK_EQ(variant.id, 0);
	CHECK_EQ(spare.id, 0);
}

namespace
{
// A record as the DX12 cache has it: the variants of the state and of the spare.
struct VariantRecord
{
	FakeState* m_pState = nullptr;
	FakeState* m_spare = nullptr;
	FakeVariant geometry;
	FakeVariant spareGeometry;
};

struct Failures
{
	int count = 0;
	long code = 0;
	void operator()(long c)
	{
		++count;
		code = c;
	}
};
} // namespace

TEST(dx10_sampler_variants_switch_record_off_drops_the_variant_and_leaves_the_state_to_the_cache)
{
	FakeDevice device;
	FakeDesc base;
	base.filter = kAnisotropic;
	VariantRecord record;
	device(base, &record.m_pState);
	FakeState* const state = record.m_pState;
	record.geometry.id = 7;
	Failures failures;

	CHECK(!dx10_sampler_variants::switch_record<FakeDesc>(record, false, Anisotropy{16}, device, failures));
	CHECK(record.m_pState == state); // the cache re-creates it on its own path
	CHECK_EQ(record.geometry.id, 0); // the variant of the state about to be replaced is gone
	CHECK_EQ(device.creates, 1);
	CHECK_EQ(failures.count, 0);
}

TEST(dx10_sampler_variants_switch_record_moves_each_variant_with_its_state)
{
	FakeDevice device;
	FakeDesc base;
	base.filter = kAnisotropic;
	VariantRecord record;
	device(base, &record.m_pState);
	FakeState* const level1 = record.m_pState;
	record.geometry.id = 1; // the variant made for the level-1 state
	Failures failures;

	CHECK(dx10_sampler_variants::switch_record<FakeDesc>(record, true, Anisotropy{16}, device, failures));
	FakeState* const level16 = record.m_pState;
	CHECK(level16 != level1);
	CHECK_EQ(record.geometry.id, 0); // the new state has no variant yet
	CHECK_EQ(record.spareGeometry.id, 1); // the level-1 variant waits with its state
	record.geometry.id = 16; // the renderer makes the variant of the level-16 state

	CHECK(dx10_sampler_variants::switch_record<FakeDesc>(record, true, Anisotropy{1}, device, failures));
	CHECK(record.m_pState == level1);
	CHECK_EQ(record.geometry.id, 1);
	CHECK_EQ(record.spareGeometry.id, 16);

	CHECK(dx10_sampler_variants::switch_record<FakeDesc>(record, true, Anisotropy{16}, device, failures));
	CHECK(record.m_pState == level16);
	CHECK_EQ(record.geometry.id, 16);
	CHECK_EQ(record.spareGeometry.id, 1);
	CHECK_EQ(device.creates, 2);
	CHECK_EQ(failures.count, 0);
}

TEST(dx10_sampler_variants_switch_record_reports_a_failed_create)
{
	FakeDevice device;
	FakeDesc base;
	base.filter = kAnisotropic;
	VariantRecord record;
	device(base, &record.m_pState);
	record.geometry.id = 3;
	Failures failures;

	device.fail = true;
	CHECK(dx10_sampler_variants::switch_record<FakeDesc>(record, true, Anisotropy{16}, device, failures));
	CHECK_EQ(failures.count, 1);
	CHECK_EQ(failures.code, static_cast<long>(0x8007000EUL));
	CHECK(record.m_pState == nullptr);
	CHECK_EQ(record.geometry.id, 0);
	CHECK_EQ(device.live(), 0);
}

TEST(dx10_sampler_variants_release_extras_leaves_nothing_behind)
{
	FakeDevice device;
	FakeDesc base;
	base.filter = kAnisotropic;
	VariantRecord record;
	device(base, &record.m_pState);
	Failures failures;
	dx10_sampler_variants::switch_record<FakeDesc>(record, true, Anisotropy{16}, device, failures);
	record.geometry.id = 16;
	record.spareGeometry.id = 1;
	FakeState* const spare = record.m_spare;

	record.m_pState->Release(); // the cache releases the state itself
	record.m_pState = nullptr;
	dx10_sampler_variants::release_extras(record);
	CHECK(record.m_spare == nullptr);
	CHECK_EQ(spare->refs, 0);
	CHECK_EQ(record.geometry.id, 0);
	CHECK_EQ(record.spareGeometry.id, 0);
	CHECK_EQ(device.live(), 0); // no state leaks

	dx10_sampler_variants::release_extras(record); // a second release finds nothing to release
	CHECK_EQ(spare->refs, 0);

	// a DX11 record has no variants: only the spare goes
	Record plain = first_state(device, base);
	dx10_sampler_variants::retarget<FakeDesc>(plain, Anisotropy{16}, device);
	FakeState* const plain_spare = plain.m_spare;
	dx10_sampler_variants::release_extras(plain);
	CHECK(plain.m_spare == nullptr);
	CHECK_EQ(plain_spare->refs, 0);
	dx10_sampler_variants::forget_variant(plain); // compiles and does nothing without a variant
}
