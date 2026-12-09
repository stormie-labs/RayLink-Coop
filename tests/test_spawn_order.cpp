#include "test_util.h"
#include "coop_spawn_order.h"

#include <algorithm>
#include <numeric>

namespace
{
using coop::spawn_order::Rank;
struct Item
{
    int id;
    int* moves = nullptr;
    Item() = default;

    Item(int i, int& count) : id(i), moves(&count) {}
    Item(Item&& other) noexcept : id(other.id), moves(other.moves) { ++*moves; }
    Item& operator=(const Item&) = delete;
    Item(const Item&) = delete;
    Item& operator=(Item&& other) noexcept
    {
        id = other.id;
        moves = other.moves;
        ++*moves;
        return *this;
    }
};

void check_order(const std::vector<int>& keys)
{
    const int n = static_cast<int>(keys.size());
    std::vector<int> expected(n), reads(n);
    std::iota(expected.begin(), expected.end(), 0);
    std::stable_sort(expected.begin(), expected.end(), [&](int a, int b) { return keys[a] > keys[b]; });

    int moves = 0;
    struct Queue : std::vector<Item>
    {
        using std::vector<Item>::vector;
        // xalloc can route push_back through construct(pointer, const T&).
        void push_back(Item&&) = delete;
    };
    Queue queue;
    queue.reserve(n);
    for (int i = 0; i < n; ++i)
        queue.emplace_back(i, moves);

    coop::spawn_order::sort(queue, [&](const Item& item) {
        ++reads[item.id];
        return static_cast<Rank>(keys[item.id]);
    });

    CHECK_EQ(queue.size(), keys.size());
    CHECK_EQ(moves, std::is_sorted(expected.begin(), expected.end()) ? 0 : n);
    for (int i = 0; i < n; ++i)
    {
        CHECK_EQ(reads[i], n > 1 ? 1 : 0);
        CHECK_EQ(queue.at(i).id, expected[i]);
    }
}
}

TEST(spawn_order_matches_stable_sort)
{
    // Exhaust every sequence of up to eight priorities, including empty and all ties.
    for (int n = 0, combinations = 1; n <= 8; ++n, combinations *= 3)
    {
        for (int code = 0; code < combinations; ++code)
        {
            std::vector<int> keys(n);
            int digits = code;
            for (int& key : keys)
            {
                key = digits % 3;
                digits /= 3;
            }
            check_order(keys);
        }
    }
}

TEST(spawn_order_buffer_boundary)
{
    for (int n : {63, 64, 65, 512})
    {
        std::vector<int> keys(n);
        check_order(keys);
        for (int i = 0; i < n; ++i)
            keys[i] = i % 3;
        check_order(keys);
    }
}

TEST(spawn_order_invalid_rank_preserves_queue)
{
    std::vector<int> queue{0, 2, 255, 1};
    const auto original = queue;
    int reads = 0;
    coop::spawn_order::sort(queue, [&](int value) {
        ++reads;
        return static_cast<Rank>(value);
    });
    CHECK(queue == original);
    CHECK_EQ(reads, 4);
}
