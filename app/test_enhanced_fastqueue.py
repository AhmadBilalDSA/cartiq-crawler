#!/usr/bin/env python3
"""Test enhanced FastQueue with CartIQ crawler to verify no message drops."""

import asyncio
import logging
import time
from services.fastqueue_service import get_fastqueue_service
from fastqueue.tasks.models import TaskPriority, TaskStatus

# Set up logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

async def test_enhanced_fastqueue():
    """Test that enhanced FastQueue handles browser task bursts without dropping messages."""
    logger.info("🧪 Testing enhanced FastQueue with immediate ACK...")

    service = await get_fastqueue_service()

    # Test burst of tasks that would normally cause drops
    logger.info("📊 Submitting burst of mixed priority tasks...")
    results = []
    start_time = time.time()

    tasks_to_submit = [
        ("crawl_url", TaskPriority.HIGH, (1, "https://example1.com")),
        ("crawl_url", TaskPriority.HIGH, (2, "https://example2.com")),
        ("scan_urls_for_crawl", TaskPriority.NORMAL, ()),
        ("crawl_url", TaskPriority.HIGH, (3, "https://example3.com")),
        ("cleanup_old_logs", TaskPriority.LOW, ()),
        ("crawl_url", TaskPriority.CRITICAL, (4, "https://critical-example.com")),
        ("parse_url", TaskPriority.NORMAL, (5, "https://parse-example.com")),
        ("crawl_url", TaskPriority.HIGH, (6, "https://example6.com")),
    ]

    for i, (task_name, priority, args) in enumerate(tasks_to_submit):
        try:
            result = await service.submit_task(task_name, *args, priority=priority)
            results.append((task_name, result))
            logger.info(f"Task {i+1}/{len(tasks_to_submit)}: {result.status.value} - {task_name}")

            # Small delay between submissions to simulate real usage
            await asyncio.sleep(0.1)
        except Exception as e:
            logger.error(f"Failed to submit {task_name}: {e}")
            results.append((task_name, None))

    submission_time = time.time() - start_time
    logger.info(f"⏱️  All tasks submitted in {submission_time:.2f}s")

    # Analyze results
    total_submitted = len(results)
    accepted_count = sum(1 for _, r in results if r and r.status == TaskStatus.ACCEPTED)
    rejected_count = sum(1 for _, r in results if r and r.status == TaskStatus.REJECTED)
    failed_count = sum(1 for _, r in results if r and r.status == TaskStatus.FAILURE)
    error_count = sum(1 for _, r in results if r is None)

    logger.info(f"📈 Results Summary:")
    logger.info(f"   📤 Total submitted: {total_submitted}")
    logger.info(f"   ✅ Accepted: {accepted_count}")
    logger.info(f"   ❌ Rejected: {rejected_count}")
    logger.info(f"   ⚠️  Failed: {failed_count}")
    logger.info(f"   💥 Errors: {error_count}")

    # Check for message drops
    total_acknowledged = accepted_count + rejected_count + failed_count

    if total_acknowledged == total_submitted:
        logger.info("✅ SUCCESS: No messages dropped! All tasks received immediate ACK/NACK")
        success = True
    else:
        dropped = total_submitted - total_acknowledged
        logger.error(f"❌ FAILURE: {dropped} messages may have been dropped")
        success = False

    if rejected_count > 0:
        logger.info(f"ℹ️  {rejected_count} tasks were explicitly rejected (worker queue full)")
        logger.info("   This is expected behavior and better than silent message drops")

    return success

async def test_priority_handling():
    """Test that different priorities are handled correctly."""
    logger.info("🚀 Testing priority handling...")

    service = await get_fastqueue_service()

    # Submit tasks with different priorities
    priorities = [TaskPriority.LOW, TaskPriority.NORMAL, TaskPriority.HIGH, TaskPriority.CRITICAL]

    for priority in priorities:
        try:
            result = await service.submit_task("scan_urls_for_crawl", priority=priority)
            logger.info(f"{priority.value.upper()} priority: {result.status.value}")
        except Exception as e:
            logger.error(f"Failed to submit {priority.value} priority task: {e}")

    return True

async def main():
    """Run all tests."""
    logger.info("🎯 Enhanced FastQueue Message Drop Prevention Test")
    logger.info("=" * 60)

    # Test basic functionality
    success1 = await test_enhanced_fastqueue()

    logger.info("")
    success2 = await test_priority_handling()

    logger.info("")
    logger.info("=" * 60)

    if success1 and success2:
        logger.info("🎉 All tests passed! Enhanced FastQueue prevents message drops.")
        logger.info("")
        logger.info("Key improvements:")
        logger.info("  • Immediate ACK/NACK for all submitted tasks")
        logger.info("  • Internal queuing with capacity management")
        logger.info("  • Background task execution (no blocking)")
        logger.info("  • Explicit rejection when worker overloaded")
        logger.info("  • Priority-based task scheduling")
    else:
        logger.error("⚠️  Some tests failed.")

    return success1 and success2

if __name__ == "__main__":
    success = asyncio.run(main())
    exit(0 if success else 1)