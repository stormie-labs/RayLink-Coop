// Only a native callback can return control to the binder after a fault.
#include "test_util.h"
#include "coop_native_fault_rules.h"

TEST(native_fault_only_a_c_callback_can_recover)
{
	using namespace coop::native_fault;
	constexpr unsigned long access = 0xc0000005, overflow = 0xc00000fd, other = 0xc0000094;
	for (auto state : {LUAJIT_VM_C, LUAJIT_VM_INTERP, LUAJIT_VM_TRACE, LUAJIT_VM_RECORD,
	                   LUAJIT_VM_OPT, LUAJIT_VM_ASM, LUAJIT_VM_GC, LUAJIT_VM_EXIT, LUAJIT_VM_UNKNOWN})
	{
		const auto expected = state == LUAJIT_VM_C ? Action::Recover : Action::Stop;
		CHECK(decide(state, access) == expected);
		CHECK(decide(state, other) == expected);
		CHECK(decide(state, overflow) == Action::Drop);
	}
}
